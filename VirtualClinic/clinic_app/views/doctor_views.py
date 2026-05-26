"""
Doctor Views — Clinical workspace for approved doctors.
=========================================================

Surface
-------
* ``DoctorDashboardView``       – KPI strip, today's appointments,
                                   filterable appointment matrix
                                   (Upcoming/Completed/Cancelled), schedule
                                   grid, reviews summary.
* ``ScheduleManagementView``    – Add or remove availability slots.
* ``AppointmentStatusView``     – Transition appointment status with strict
                                   state-machine validation.
* ``EHRManagementView``         – Create EHR records for completed
                                   consultations. Mutability is gated to
                                   the *assigned* doctor of the appointment.

Security
--------
* ``DoctorRequiredMixin`` enforces auth + role + admin-approval status.
* All write endpoints are POST-only.
* ``EHRManagementView`` performs an explicit ownership check
  (``appointment.doctor_id == request.user.doctor_profile.doctor_id``)
  so even a forged ``appointment_id`` from a different doctor is rejected.
* All free-text inputs flow through ``forms.py`` cleaners which escape
  HTML and reject script/iframe payloads.
"""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Avg
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_POST

from clinic_app.forms import AppointmentStatusForm, EHRForm, ScheduleForm
from clinic_app.models import (
    Appointment,
    Doctor,
    E_Health_Record,
    Payment,
    Review,
    Schedule,
)


# ---------------------------------------------------------------------------
# RBAC MIXIN
# ---------------------------------------------------------------------------

class DoctorRequiredMixin(LoginRequiredMixin):
    """
    Allow only authenticated, approved doctors past this point.

    A pending or rejected doctor that somehow obtains a session is forced
    back to the login page with an explanatory flashed message.
    """

    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please sign in to access the doctor portal.')
            return redirect(self.login_url)
        if request.user.role != 'DOCTOR':
            messages.error(request, 'Access denied. Doctor credentials required.')
            return redirect('login')
        try:
            doctor = request.user.doctor_profile
        except Doctor.DoesNotExist:
            messages.error(request, 'Doctor profile not found.')
            return redirect('login')
        if not doctor.is_approved:
            messages.warning(
                request,
                'Your account has not been approved by the administrator yet.',
            )
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------

class DoctorDashboardView(DoctorRequiredMixin, View):
    """
    Clinical workflow console for the logged-in doctor. Displays the
    today-list, filterable appointment matrix, schedule grid, KPIs, and
    recent patient reviews.
    """

    template_name = 'doctor/dashboard.html'
    VALID_FILTERS = {'upcoming', 'completed', 'cancelled'}

    def get(self, request):
        doctor = request.user.doctor_profile

        # ---- KPI strip ----
        appts = Appointment.objects.filter(doctor=doctor)
        total_appointments = appts.count()
        pending_count = appts.filter(status='PENDING').count()
        confirmed_count = appts.filter(status='CONFIRMED').count()
        completed_count = appts.filter(status='COMPLETED').count()
        cancelled_count = appts.filter(status='CANCELLED').count()

        # ---- Filterable matrix (Upcoming / Completed / Cancelled) ----
        active_filter = request.GET.get('filter', 'upcoming').lower()
        if active_filter not in self.VALID_FILTERS:
            active_filter = 'upcoming'

        matrix_qs = appts.select_related('patient__user', 'schedule')
        if active_filter == 'completed':
            filtered_appointments = matrix_qs.filter(status='COMPLETED')
        elif active_filter == 'cancelled':
            filtered_appointments = matrix_qs.filter(status='CANCELLED')
        else:  # upcoming
            filtered_appointments = matrix_qs.filter(
                status__in=['PENDING', 'CONFIRMED'],
            ).order_by('appointment_date')

        # ---- Today's appointments (separate panel) ----
        today = timezone.localdate()
        todays_appointments = (
            appts.filter(appointment_date__date=today)
            .select_related('patient__user', 'schedule')
            .order_by('schedule__start_time')
        )

        # ---- Schedule grid ----
        upcoming_schedules = (
            Schedule.objects.filter(doctor=doctor, available_date__gte=today)
            .order_by('available_date', 'start_time')[:30]
        )

        # ---- Earnings (paid invoices only) ----
        paid_invoices = Payment.objects.filter(
            appointment__doctor=doctor,
            status='PAID',
        )
        total_earnings = sum(p.amount for p in paid_invoices)

        # ---- Reviews summary ----
        reviews = (
            Review.objects.filter(doctor=doctor)
            .select_related('patient__user')
            .order_by('-review_date')[:5]
        )
        avg_rating = Review.objects.filter(doctor=doctor).aggregate(
            avg=Avg('rating'),
        )['avg']

        context = {
            'doctor': doctor,
            'total_appointments': total_appointments,
            'pending_count': pending_count,
            'confirmed_count': confirmed_count,
            'completed_count': completed_count,
            'cancelled_count': cancelled_count,
            'todays_appointments': todays_appointments,
            'filtered_appointments': filtered_appointments,
            'active_filter': active_filter,
            'upcoming_schedules': upcoming_schedules,
            'total_earnings': total_earnings,
            'reviews': reviews,
            'avg_rating': round(avg_rating, 1) if avg_rating is not None else 0,
        }
        return render(request, self.template_name, context)


# ---------------------------------------------------------------------------
# SCHEDULE MANAGEMENT
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class ScheduleManagementView(DoctorRequiredMixin, View):
    """
    Add or delete availability slots for the logged-in doctor.

    Dispatches on the ``action`` POST field (``add_schedule`` /
    ``delete_schedule``). The add flow goes through ``ScheduleForm`` for
    validation; the delete flow checks ownership before destroying the row.
    """

    def post(self, request):
        action = request.POST.get('action', '').strip().lower()
        doctor = request.user.doctor_profile

        if action == 'add_schedule':
            return self._add(request, doctor)
        if action == 'delete_schedule':
            return self._delete(request, doctor)

        messages.error(request, 'Unknown schedule action.')
        return redirect('doctor_dashboard')

    def _add(self, request, doctor: Doctor):
        form = ScheduleForm(request.POST)
        if not form.is_valid():
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f'{field}: {err}')
            return redirect('doctor_dashboard')

        schedule = form.save(commit=False)
        schedule.doctor = doctor
        schedule.save()
        messages.success(request, 'Availability slot added.')
        return redirect('doctor_dashboard')

    def _delete(self, request, doctor: Doctor):
        schedule_id = request.POST.get('schedule_id', '').strip()
        # Note: filter by doctor here so a forged ID belonging to another
        # doctor returns 404 instead of letting the cross-doctor delete go.
        schedule = get_object_or_404(
            Schedule, schedule_id=schedule_id, doctor=doctor,
        )
        # Prevent removing a slot that already has an active appointment.
        active_booked = Appointment.objects.filter(
            schedule=schedule,
            status__in=['PENDING', 'CONFIRMED'],
        ).exists()
        if active_booked:
            messages.error(
                request,
                'Cannot remove a slot that already has an active appointment.',
            )
            return redirect('doctor_dashboard')

        schedule.delete()
        messages.success(request, 'Slot removed.')
        return redirect('doctor_dashboard')


# ---------------------------------------------------------------------------
# APPOINTMENT STATUS TRANSITION
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class AppointmentStatusView(DoctorRequiredMixin, View):
    """
    Transition an appointment's status. Strict state-machine enforcement
    is delegated to ``AppointmentStatusForm``.
    """

    def post(self, request, appointment_id: int):
        doctor = request.user.doctor_profile
        appointment = get_object_or_404(
            Appointment, appointment_id=appointment_id, doctor=doctor,
        )

        form = AppointmentStatusForm(
            request.POST,
            current_status=appointment.status,
        )
        if not form.is_valid():
            for err in form.errors.get('status', []):
                messages.error(request, err)
            return redirect('doctor_dashboard')

        appointment.status = form.cleaned_data['status']
        appointment.save(update_fields=['status'])
        messages.success(
            request,
            f'Appointment marked as {appointment.get_status_display()}.',
        )
        return redirect('doctor_dashboard')


# ---------------------------------------------------------------------------
# EHR — write/update with mutability guard
# ---------------------------------------------------------------------------

class EHRManagementView(DoctorRequiredMixin, View):
    """
    EHR workstation — list existing records and create new ones for
    completed consultations.

    Mutability guard
    ----------------
    The doctor can only attach an EHR to an appointment whose ``doctor``
    foreign key points to the *same* doctor profile as the logged-in user.
    The check is enforced via the ``get_object_or_404(... doctor=doctor)``
    filter; an attempt to write against another doctor's appointment
    returns 404.
    """

    template_name = 'doctor/ehr_management.html'

    # ---- GET ----

    def get(self, request):
        doctor = request.user.doctor_profile

        completed_without_ehr = (
            Appointment.objects.filter(doctor=doctor, status='COMPLETED')
            .filter(ehr_record__isnull=True)
            .select_related('patient__user', 'schedule')
            .order_by('-appointment_date')
        )

        existing_ehrs = (
            E_Health_Record.objects.filter(doctor=doctor)
            .select_related('patient__user', 'appointment')
            .order_by('-appointment__appointment_date')
        )

        context = {
            'doctor': doctor,
            'completed_without_ehr': completed_without_ehr,
            'existing_ehrs': existing_ehrs,
        }
        return render(request, self.template_name, context)

    # ---- POST: create EHR ----

    @transaction.atomic
    def post(self, request):
        doctor = request.user.doctor_profile
        form = EHRForm(request.POST)
        if not form.is_valid():
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f'{field}: {err}')
            return redirect('ehr_management')

        # Mutability guard — appointment must belong to *this* doctor
        # AND be in COMPLETED state AND not already have an EHR.
        appointment_id = form.cleaned_data['appointment_id']
        appointment = get_object_or_404(
            Appointment,
            appointment_id=appointment_id,
            doctor=doctor,
            status='COMPLETED',
        )
        if hasattr(appointment, 'ehr_record'):
            messages.error(request, 'EHR record already exists for this appointment.')
            return redirect('ehr_management')

        E_Health_Record.objects.create(
            appointment=appointment,
            patient=appointment.patient,
            doctor=doctor,
            diagnosis=form.cleaned_data['diagnosis'],
            prescription=form.cleaned_data['prescription'],
        )
        messages.success(request, 'Electronic Health Record saved.')
        return redirect('ehr_management')
