"""
Doctor Views - Schedule Management & Medical Record Operations
===============================================================
Handles doctor dashboard, schedule configuration, appointment management,
EHR charting, earnings tracking, and review monitoring.
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.views import View
from django.utils import timezone
from django.db.models import Sum, Count, Avg
from datetime import datetime

from clinic_app.models import (
    Doctor, Schedule, Appointment, E_Health_Record,
    Patient, Payment, Review
)


class DoctorRequiredMixin(LoginRequiredMixin):
    """
    Custom mixin enforcing DOCTOR role access with approval validation.
    Blocks unapproved doctors from accessing operational views.
    """
    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please log in to access the doctor portal.')
            return redirect(self.login_url)
        if request.user.role != 'DOCTOR':
            messages.error(request, 'Access denied. Doctor credentials required.')
            return redirect('login')
        try:
            doctor = request.user.doctor_profile
            if not doctor.is_approved:
                messages.warning(request, 'Your account has not been approved yet.')
                return redirect('login')
        except Doctor.DoesNotExist:
            messages.error(request, 'Doctor profile not found.')
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


class DoctorDashboardView(DoctorRequiredMixin, View):
    """
    Clinical Workflow Console - Master queuing board for consultations.
    Displays scheduled appointments, stats, and quick actions.
    """
    template_name = 'doctor/dashboard.html'

    def get(self, request):
        doctor = request.user.doctor_profile

        # Appointment statistics
        total_appointments = Appointment.objects.filter(doctor=doctor).count()
        pending_appointments = Appointment.objects.filter(
            doctor=doctor, status='PENDING'
        )
        confirmed_appointments = Appointment.objects.filter(
            doctor=doctor, status='CONFIRMED'
        )
        completed_appointments = Appointment.objects.filter(
            doctor=doctor, status='COMPLETED'
        ).count()

        # Today's appointments
        today = timezone.now().date()
        todays_appointments = Appointment.objects.filter(
            doctor=doctor,
            appointment_date__date=today
        ).select_related('patient__user', 'schedule')

        # Upcoming schedules
        upcoming_schedules = Schedule.objects.filter(
            doctor=doctor,
            available_date__gte=today
        ).order_by('available_date', 'start_time')[:10]

        # Earnings summary
        total_earnings = Payment.objects.filter(
            appointment__doctor=doctor
        ).count() * doctor.consultation_fee

        # Reviews
        reviews = Review.objects.filter(doctor=doctor).order_by('-review_date')[:5]
        avg_rating = Review.objects.filter(doctor=doctor).aggregate(
            avg=Avg('rating')
        )['avg']

        context = {
            'doctor': doctor,
            'total_appointments': total_appointments,
            'pending_appointments': pending_appointments,
            'confirmed_appointments': confirmed_appointments,
            'completed_count': completed_appointments,
            'todays_appointments': todays_appointments,
            'upcoming_schedules': upcoming_schedules,
            'total_earnings': total_earnings,
            'reviews': reviews,
            'avg_rating': round(avg_rating, 1) if avg_rating else 0,
        }
        return render(request, self.template_name, context)


class ScheduleManagementView(DoctorRequiredMixin, View):
    """
    Schedule Configuration Interface - Manage availability slots.
    Allows doctors to add new slots or remove existing ones.
    """

    def post(self, request):
        doctor = request.user.doctor_profile
        action = request.POST.get('action', '').strip()

        if action == 'add_schedule':
            available_date = request.POST.get('available_date', '').strip()
            start_time = request.POST.get('start_time', '').strip()
            end_time = request.POST.get('end_time', '').strip()

            if not all([available_date, start_time, end_time]):
                messages.error(request, 'All schedule fields are required.')
                return redirect('doctor_dashboard')

            try:
                parsed_date = datetime.strptime(available_date, '%Y-%m-%d').date()
                parsed_start = datetime.strptime(start_time, '%H:%M').time()
                parsed_end = datetime.strptime(end_time, '%H:%M').time()

                if parsed_end <= parsed_start:
                    messages.error(request, 'End time must be after start time.')
                    return redirect('doctor_dashboard')

                if parsed_date < timezone.now().date():
                    messages.error(request, 'Cannot add schedule for past dates.')
                    return redirect('doctor_dashboard')

                Schedule.objects.create(
                    doctor=doctor,
                    available_date=parsed_date,
                    start_time=parsed_start,
                    end_time=parsed_end
                )
                messages.success(request, 'Schedule slot added successfully.')

            except ValueError:
                messages.error(request, 'Invalid date or time format.')

        elif action == 'delete_schedule':
            schedule_id = request.POST.get('schedule_id', '').strip()
            schedule = get_object_or_404(Schedule, schedule_id=schedule_id, doctor=doctor)
            schedule.delete()
            messages.success(request, 'Schedule slot removed successfully.')

        return redirect('doctor_dashboard')


class AppointmentStatusView(DoctorRequiredMixin, View):
    """
    Appointment state transition handler.
    Allows doctors to confirm, complete, or cancel appointments.
    """

    def post(self, request, appointment_id):
        doctor = request.user.doctor_profile
        appointment = get_object_or_404(
            Appointment,
            appointment_id=appointment_id,
            doctor=doctor
        )

        new_status = request.POST.get('status', '').strip()
        valid_transitions = {
            'PENDING': ['CONFIRMED', 'CANCELLED'],
            'CONFIRMED': ['COMPLETED', 'CANCELLED'],
        }

        allowed = valid_transitions.get(appointment.status, [])
        if new_status not in allowed:
            messages.error(
                request,
                f'Cannot transition from {appointment.status} to {new_status}.'
            )
            return redirect('doctor_dashboard')

        appointment.status = new_status
        appointment.save()
        messages.success(
            request,
            f'Appointment status updated to {appointment.get_status_display()}.'
        )
        return redirect('doctor_dashboard')


class EHRManagementView(DoctorRequiredMixin, View):
    """
    EHR Charting Engine - Create and manage electronic health records.
    Allows doctors to add diagnosis and prescriptions for completed appointments.
    """
    template_name = 'doctor/ehr_management.html'

    def get(self, request):
        doctor = request.user.doctor_profile

        # Get completed appointments without EHR
        completed_without_ehr = Appointment.objects.filter(
            doctor=doctor,
            status='COMPLETED'
        ).exclude(
            ehr_record__isnull=False
        ).select_related('patient__user', 'schedule')

        # Existing EHR records
        existing_ehrs = E_Health_Record.objects.filter(
            doctor=doctor
        ).select_related('patient__user', 'appointment').order_by('-appointment__appointment_date')

        context = {
            'doctor': doctor,
            'completed_without_ehr': completed_without_ehr,
            'existing_ehrs': existing_ehrs,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        doctor = request.user.doctor_profile
        appointment_id = request.POST.get('appointment_id', '').strip()
        diagnosis = request.POST.get('diagnosis', '').strip()
        prescription = request.POST.get('prescription', '').strip()

        if not all([appointment_id, diagnosis, prescription]):
            messages.error(request, 'All EHR fields are required.')
            return redirect('ehr_management')

        appointment = get_object_or_404(
            Appointment,
            appointment_id=appointment_id,
            doctor=doctor,
            status='COMPLETED'
        )

        # Check if EHR already exists
        if hasattr(appointment, 'ehr_record'):
            messages.error(request, 'EHR record already exists for this appointment.')
            return redirect('ehr_management')

        try:
            E_Health_Record.objects.create(
                appointment=appointment,
                patient=appointment.patient,
                doctor=doctor,
                diagnosis=diagnosis,
                prescription=prescription
            )
            messages.success(request, 'Electronic Health Record created successfully.')
        except Exception as e:
            messages.error(request, f'Failed to create EHR: {str(e)}')

        return redirect('ehr_management')
