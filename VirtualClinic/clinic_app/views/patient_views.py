"""
Patient Views - Appointment Procurement & Personal Health Timeline
===================================================================
Handles patient dashboard, appointment booking, EHR vault access,
payments, reviews, complaints, and feedback submissions.
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.views import View
from django.utils import timezone
from django.db.models import Q
from datetime import datetime

from clinic_app.models import (
    Patient, Doctor, Schedule, Appointment,
    E_Health_Record, Payment, Complaint, Review, Feedback
)



class PatientRequiredMixin(LoginRequiredMixin):
    """Custom mixin enforcing PATIENT role access."""
    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please log in to access the patient portal.')
            return redirect(self.login_url)
        if request.user.role != 'PATIENT':
            messages.error(request, 'Access denied. Patient account required.')
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


class PatientDashboardView(PatientRequiredMixin, View):
    """Patient dashboard with appointment overview and quick actions."""
    template_name = 'patient/dashboard.html'

    def get(self, request):
        patient = request.user.patient_profile
        today = timezone.now().date()

        appointments = Appointment.objects.filter(
            patient=patient
        ).select_related('doctor', 'schedule').order_by('-appointment_date')

        upcoming = appointments.filter(
            status__in=['PENDING', 'CONFIRMED'],
            appointment_date__date__gte=today
        )
        completed = appointments.filter(status='COMPLETED').count()

        # Available specializations
        specializations = Doctor.objects.filter(
            approval_status='APPROVED'
        ).values_list('specialization', flat=True).distinct()

        context = {
            'patient': patient,
            'appointments': appointments[:10],
            'upcoming_appointments': upcoming,
            'completed_count': completed,
            'specializations': specializations,
        }
        return render(request, self.template_name, context)



class BookAppointmentView(PatientRequiredMixin, View):
    """Scheduling Wizard - Browse doctors, select slots, book appointments."""
    template_name = 'patient/book_appointment.html'

    def get(self, request):
        patient = request.user.patient_profile
        specialization = request.GET.get('specialization', '').strip()
        today = timezone.now().date()

        # Get approved doctors
        doctors = Doctor.objects.filter(approval_status='APPROVED')
        if specialization:
            doctors = doctors.filter(specialization__icontains=specialization)

        # Get available schedules
        available_schedules = Schedule.objects.filter(
            doctor__approval_status='APPROVED',
            available_date__gte=today
        ).select_related('doctor').order_by('available_date', 'start_time')

        if specialization:
            available_schedules = available_schedules.filter(
                doctor__specialization__icontains=specialization
            )

        # Get all specializations for filter
        all_specializations = Doctor.objects.filter(
            approval_status='APPROVED'
        ).values_list('specialization', flat=True).distinct()

        context = {
            'patient': patient,
            'doctors': doctors,
            'available_schedules': available_schedules,
            'all_specializations': all_specializations,
            'selected_specialization': specialization,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        patient = request.user.patient_profile
        schedule_id = request.POST.get('schedule_id', '').strip()

        if not schedule_id:
            messages.error(request, 'Please select a time slot.')
            return redirect('book_appointment')

        schedule = get_object_or_404(Schedule, schedule_id=schedule_id)

        # Check if slot already booked
        existing = Appointment.objects.filter(
            schedule=schedule,
            status__in=['PENDING', 'CONFIRMED']
        ).exists()

        if existing:
            messages.error(request, 'This time slot is already booked.')
            return redirect('book_appointment')

        try:
            appointment_dt = datetime.combine(
                schedule.available_date, schedule.start_time
            )
            Appointment.objects.create(
                patient=patient,
                doctor=schedule.doctor,
                schedule=schedule,
                appointment_date=timezone.make_aware(appointment_dt),
                status='PENDING'
            )
            messages.success(
                request,
                f'Appointment booked with Dr. {schedule.doctor.doctor_name} '
                f'on {schedule.available_date} at {schedule.start_time.strftime("%H:%M")}.'
            )
        except Exception as e:
            messages.error(request, f'Booking failed: {str(e)}')

        return redirect('patient_dashboard')



class EHRVaultView(PatientRequiredMixin, View):
    """Secure Vault Timeline - View personal health records."""
    template_name = 'patient/ehr_vault.html'

    def get(self, request):
        patient = request.user.patient_profile
        ehr_records = E_Health_Record.objects.filter(
            patient=patient
        ).select_related('doctor', 'appointment').order_by('-appointment__appointment_date')

        context = {
            'patient': patient,
            'ehr_records': ehr_records,
        }
        return render(request, self.template_name, context)


class PaymentView(PatientRequiredMixin, View):
    """Payment gateway for processing consultation fees."""

    def post(self, request):
        patient = request.user.patient_profile
        appointment_id = request.POST.get('appointment_id', '').strip()

        if not appointment_id:
            messages.error(request, 'Invalid appointment reference.')
            return redirect('patient_dashboard')

        appointment = get_object_or_404(
            Appointment,
            appointment_id=appointment_id,
            patient=patient
        )

        # Check if already paid
        if Payment.objects.filter(appointment=appointment).exists():
            messages.warning(request, 'Payment already processed for this appointment.')
            return redirect('patient_dashboard')

        try:
            Payment.objects.create(
                patient=patient,
                appointment=appointment,
                amount=str(appointment.doctor.consultation_fee)
            )
            messages.success(
                request,
                f'Payment of ₹{appointment.doctor.consultation_fee} processed successfully.'
            )
        except Exception as e:
            messages.error(request, f'Payment failed: {str(e)}')

        return redirect('patient_dashboard')


class ReviewView(PatientRequiredMixin, View):
    """Submit reviews and ratings for doctors."""

    def post(self, request):
        patient = request.user.patient_profile
        doctor_id = request.POST.get('doctor_id', '').strip()
        rating = request.POST.get('rating', '').strip()
        review_text = request.POST.get('review_text', '').strip()

        if not all([doctor_id, rating, review_text]):
            messages.error(request, 'All review fields are required.')
            return redirect('patient_dashboard')

        doctor = get_object_or_404(Doctor, doctor_id=doctor_id)

        try:
            rating_val = int(rating)
            if rating_val < 1 or rating_val > 5:
                messages.error(request, 'Rating must be between 1 and 5.')
                return redirect('patient_dashboard')

            Review.objects.create(
                patient=patient,
                doctor=doctor,
                rating=rating_val,
                review_text=review_text
            )
            messages.success(request, 'Review submitted successfully.')
        except ValueError:
            messages.error(request, 'Invalid rating value.')
        except Exception as e:
            messages.error(request, f'Review submission failed: {str(e)}')

        return redirect('patient_dashboard')



class ComplaintView(PatientRequiredMixin, View):
    """Submit and view complaints."""

    def get(self, request):
        patient = request.user.patient_profile
        complaints = Complaint.objects.filter(patient=patient)
        return render(request, 'patient/dashboard.html', {
            'complaints': complaints
        })

    def post(self, request):
        patient = request.user.patient_profile
        complaint_text = request.POST.get('complaint_text', '').strip()

        if not complaint_text:
            messages.error(request, 'Complaint text cannot be empty.')
            return redirect('patient_dashboard')

        try:
            Complaint.objects.create(
                patient=patient,
                complaint_text=complaint_text
            )
            messages.success(request, 'Complaint submitted successfully.')
        except Exception as e:
            messages.error(request, f'Submission failed: {str(e)}')

        return redirect('patient_dashboard')


class FeedbackView(PatientRequiredMixin, View):
    """Submit application feedback."""

    def post(self, request):
        patient = request.user.patient_profile
        feedback_text = request.POST.get('feedback_text', '').strip()

        if not feedback_text:
            messages.error(request, 'Feedback text cannot be empty.')
            return redirect('patient_dashboard')

        try:
            Feedback.objects.create(
                patient=patient,
                feedback_text=feedback_text
            )
            messages.success(request, 'Feedback submitted successfully. Thank you!')
        except Exception as e:
            messages.error(request, f'Submission failed: {str(e)}')

        return redirect('patient_dashboard')


class CancelAppointmentView(PatientRequiredMixin, View):
    """Cancel a pending or confirmed appointment."""

    def post(self, request, appointment_id):
        patient = request.user.patient_profile
        appointment = get_object_or_404(
            Appointment,
            appointment_id=appointment_id,
            patient=patient
        )

        if appointment.status not in ['PENDING', 'CONFIRMED']:
            messages.error(request, 'This appointment cannot be cancelled.')
            return redirect('patient_dashboard')

        appointment.status = 'CANCELLED'
        appointment.save()
        messages.success(request, 'Appointment cancelled successfully.')
        return redirect('patient_dashboard')
