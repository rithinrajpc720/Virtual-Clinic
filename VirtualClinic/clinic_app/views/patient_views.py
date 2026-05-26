"""
Patient Views — Self-service portal for registered patients.
=============================================================

Surface
-------
* ``PatientDashboardView``     – appointment overview + KPIs.
* ``BookAppointmentView``      – Smart Doctor Finder + race-free booking
                                  (transaction.atomic + select_for_update).
* ``PaymentView``              – mark a pending invoice as PAID.
* ``ReviewView`` / ``ComplaintView`` / ``FeedbackView``
                                – sanitised free-text engagement widgets.
* ``CancelAppointmentView``    – patient cancels own pending/confirmed appt.
* ``EHRVaultView``             – printable chronological EHR timeline.

Concurrency
-----------
``BookAppointmentView.post`` wraps the lock+check+insert sequence in a
single Django transaction with ``select_for_update`` on the targeted
``Schedule`` row plus a defensive existence check against the
``Appointment`` table. The model layer also enforces a
``UniqueConstraint(schedule, condition=~Q(status='CANCELLED'))`` so even
if the row-lock primitive is unavailable on SQLite, the database itself
rejects the duplicate insert.

Security
--------
* ``PatientRequiredMixin`` enforces auth + role.
* All EHR queries are filtered by ``patient=request.user.patient_profile``
  so cross-patient EHR access is impossible.
* Free-text inputs flow through forms.py cleaners (HTML-escaped, scripts
  rejected) before persistence.
"""
from __future__ import annotations

from datetime import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.utils import IntegrityError
from django.db.models import Avg, Count, Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_POST

from clinic_app.forms import (
    BookingForm,
    ComplaintForm,
    FeedbackForm,
    ReviewForm,
)
from clinic_app.models import (
    Appointment,
    Complaint,
    Doctor,
    E_Health_Record,
    Feedback,
    Patient,
    Payment,
    Review,
    Schedule,
    Specialization,
)


# ---------------------------------------------------------------------------
# RBAC MIXIN
# ---------------------------------------------------------------------------

class PatientRequiredMixin(LoginRequiredMixin):
    """Allow only authenticated users with ``role == PATIENT``."""

    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please sign in to access the patient portal.')
            return redirect(self.login_url)
        if request.user.role != 'PATIENT':
            messages.error(request, 'Access denied. Patient account required.')
            return redirect('login')
        try:
            request.user.patient_profile
        except Patient.DoesNotExist:
            messages.error(request, 'Patient profile not found.')
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------

class PatientDashboardView(PatientRequiredMixin, View):
    """KPI strip + appointment list + engagement widget anchors."""

    template_name = 'patient/dashboard.html'

    def get(self, request):
        patient = request.user.patient_profile
        today = timezone.localdate()

        appointments = (
            Appointment.objects.filter(patient=patient)
            .select_related('doctor', 'schedule')
            .prefetch_related(
                Prefetch(
                    'payments',
                    queryset=Payment.objects.order_by('-payment_date'),
                ),
            )
            .order_by('-appointment_date')
        )

        upcoming = appointments.filter(
            status__in=['PENDING', 'CONFIRMED'],
            appointment_date__date__gte=today,
        )
        completed_count = appointments.filter(status='COMPLETED').count()
        cancelled_count = appointments.filter(status='CANCELLED').count()

        # Doctors the patient has had a COMPLETED appt with — eligible to review
        reviewable_doctors = (
            Doctor.objects.filter(
                appointments__patient=patient,
                appointments__status='COMPLETED',
            )
            .distinct()
            .order_by('doctor_name')
        )

        # Recent complaints filed by this patient (so they can see admin replies)
        my_complaints = Complaint.objects.filter(patient=patient).order_by(
            '-complaint_date',
        )[:5]

        context = {
            'patient': patient,
            'appointments': appointments[:15],
            'upcoming_appointments': upcoming,
            'upcoming_count': upcoming.count(),
            'completed_count': completed_count,
            'cancelled_count': cancelled_count,
            'reviewable_doctors': reviewable_doctors,
            'my_complaints': my_complaints,
        }
        return render(request, self.template_name, context)


# ---------------------------------------------------------------------------
# SMART DOCTOR FINDER + BOOKING
# ---------------------------------------------------------------------------

class BookAppointmentView(PatientRequiredMixin, View):
    """
    Smart Doctor Finder (GET) and atomic booking (POST).

    GET assembles a card-grid context of approved doctors with their next
    available slots, optionally filtered by specialisation, location
    keyword, and a max-fee cap.

    POST runs the booking sequence inside a database transaction:
    1. Validate the form (rejects past slots, inactive doctors).
    2. Acquire a row lock on the targeted Schedule (``select_for_update``).
    3. Re-check that no active appointment exists for that schedule.
    4. Create the Appointment and the matching pending Payment ledger row.

    The model-level UniqueConstraint provides a final guarantee against
    double-booking even if the DB backend ignores ``select_for_update``.
    """

    template_name = 'patient/book_appointment.html'
    FEE_BANDS = [200, 500, 1000, 2000, 5000]

    # ---- GET ----

    def get(self, request):
        patient = request.user.patient_profile
        specialization = request.GET.get('specialization', '').strip()
        location = request.GET.get('location', '').strip()
        max_fee_raw = request.GET.get('max_fee', '').strip()
        today = timezone.localdate()

        doctors = Doctor.objects.filter(approval_status='APPROVED')
        if specialization:
            doctors = doctors.filter(specialization__icontains=specialization)
        max_fee_value = None
        if max_fee_raw:
            try:
                max_fee_value = int(max_fee_raw)
                doctors = doctors.filter(consultation_fee__lte=max_fee_value)
            except ValueError:
                max_fee_value = None
                messages.warning(request, 'Max fee must be a number — filter ignored.')

        # ---- Future-only schedule slots that are not currently locked
        # ---- by an active appointment. ----
        booked_schedule_ids = Appointment.objects.filter(
            status__in=['PENDING', 'CONFIRMED'],
        ).values_list('schedule_id', flat=True)

        all_open_slots = (
            Schedule.objects.filter(
                doctor__in=doctors,
                available_date__gte=today,
            )
            .exclude(schedule_id__in=booked_schedule_ids)
            .select_related('doctor')
            .order_by('available_date', 'start_time')
        )

        # Group slots by doctor to feed the card grid
        doctor_cards = []
        # Pre-compute review aggregates per doctor in one query
        rating_lookup = {
            r['doctor']: r
            for r in Review.objects.filter(doctor__in=doctors)
            .values('doctor')
            .annotate(avg=Avg('rating'), reviews=Count('review_id'))
        }
        for doc in doctors:
            slots = [s for s in all_open_slots if s.doctor_id == doc.doctor_id]
            agg = rating_lookup.get(doc.doctor_id, {})
            doctor_cards.append({
                'doctor': doc,
                'slots': slots,
                'slot_count': len(slots),
                'avg_rating': round(agg.get('avg') or 0, 1),
                'review_count': agg.get('reviews') or 0,
            })
        # Doctors with available slots first, then by rating
        doctor_cards.sort(key=lambda c: (-c['slot_count'], -c['avg_rating']))

        # Specialisation list for the filter — admin reference table
        all_specializations = list(
            Specialization.objects.filter(is_active=True)
            .values_list('name', flat=True),
        )
        if not all_specializations:
            # Fall back to in-use specialisations from approved doctors
            all_specializations = list(
                Doctor.objects.filter(approval_status='APPROVED')
                .values_list('specialization', flat=True)
                .distinct(),
            )

        context = {
            'patient': patient,
            'doctor_cards': doctor_cards,
            'all_specializations': all_specializations,
            'selected_specialization': specialization,
            'selected_location': location,
            'selected_max_fee': max_fee_raw,
            'fee_bands': self.FEE_BANDS,
        }
        return render(request, self.template_name, context)

    # ---- POST ----

    def post(self, request):
        patient = request.user.patient_profile
        form = BookingForm(request.POST)
        if not form.is_valid():
            for errs in form.errors.values():
                for err in errs:
                    messages.error(request, err)
            return redirect('book_appointment')

        schedule_id = form.cleaned_data['schedule_id']
        try:
            self._book(patient, schedule_id)
        except SlotUnavailable as exc:
            messages.error(request, str(exc))
            return redirect('book_appointment')

        messages.success(
            request,
            'Appointment booked. A pending payment has been added to your invoice queue.',
        )
        return redirect('patient_dashboard')

    # ---- helpers ----

    @staticmethod
    def _book(patient: Patient, schedule_id: int) -> Appointment:
        """
        Race-condition-free booking sequence.

        Wraps the entire lock-check-insert sequence in a single
        ``transaction.atomic()`` block. ``select_for_update()`` acquires a
        row lock on the schedule (no-op on SQLite but enforced on
        Postgres/MySQL).  The model-level UniqueConstraint provides the
        final guarantee — if two requests race past the row lock, only one
        can win the INSERT.
        """
        with transaction.atomic():
            schedule = (
                Schedule.objects
                .select_for_update()
                .select_related('doctor')
                .filter(pk=schedule_id)
                .first()
            )
            if schedule is None:
                raise SlotUnavailable('That slot no longer exists.')

            # Re-check inside the lock that no active appointment exists yet.
            already_taken = Appointment.objects.filter(
                schedule=schedule,
                status__in=['PENDING', 'CONFIRMED'],
            ).exists()
            if already_taken:
                raise SlotUnavailable('That slot was just booked by someone else.')

            appt_dt = datetime.combine(schedule.available_date, schedule.start_time)
            appt_dt = timezone.make_aware(appt_dt, timezone.get_current_timezone())

            try:
                appointment = Appointment.objects.create(
                    patient=patient,
                    doctor=schedule.doctor,
                    schedule=schedule,
                    appointment_date=appt_dt,
                    status='PENDING',
                )
            except IntegrityError as exc:
                # The UniqueConstraint refused the insert — concurrent winner.
                raise SlotUnavailable(
                    'That slot was just booked by someone else.',
                ) from exc

            # Auto-injected pending invoice into the Payment ledger.
            Payment.objects.create(
                patient=patient,
                appointment=appointment,
                amount=schedule.doctor.consultation_fee,
                status='PENDING',
            )
            return appointment


class SlotUnavailable(Exception):
    """Booking attempt that lost the race or hit a stale slot reference."""


# ---------------------------------------------------------------------------
# PAYMENT
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class PaymentView(PatientRequiredMixin, View):
    """
    Mark the pending invoice for a given appointment as PAID.

    The atomic block ensures that, even if the patient double-clicks the
    pay button, only the first request transitions PENDING→PAID; the
    second sees the row already PAID and flashes a benign warning.
    """

    def post(self, request):
        patient = request.user.patient_profile
        appointment_id = request.POST.get('appointment_id', '').strip()
        if not appointment_id.isdigit():
            messages.error(request, 'Invalid appointment reference.')
            return redirect('patient_dashboard')

        appointment = get_object_or_404(
            Appointment,
            appointment_id=int(appointment_id),
            patient=patient,
        )

        with transaction.atomic():
            invoice = (
                Payment.objects
                .select_for_update()
                .filter(appointment=appointment)
                .order_by('payment_id')
                .first()
            )
            if invoice is None:
                # Defensive — a payment row should always exist post-booking.
                Payment.objects.create(
                    patient=patient,
                    appointment=appointment,
                    amount=appointment.doctor.consultation_fee,
                    status='PAID',
                )
                messages.success(request, 'Payment recorded.')
                return redirect('patient_dashboard')

            if invoice.status == 'PAID':
                messages.warning(
                    request,
                    'Payment for this appointment has already been processed.',
                )
                return redirect('patient_dashboard')

            invoice.status = 'PAID'
            invoice.save(update_fields=['status'])

        messages.success(
            request,
            f'Payment of INR {invoice.amount} recorded successfully.',
        )
        return redirect('patient_dashboard')


# ---------------------------------------------------------------------------
# REVIEW / COMPLAINT / FEEDBACK widgets
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class ReviewView(PatientRequiredMixin, View):
    """Submit a 1–5 star review for a doctor the patient has consulted."""

    def post(self, request):
        patient = request.user.patient_profile
        form = ReviewForm(request.POST)
        if not form.is_valid():
            for errs in form.errors.values():
                for err in errs:
                    messages.error(request, err)
            return redirect('patient_dashboard')

        doctor_id = form.cleaned_data['doctor_id']
        # Confirm the patient has actually had a completed appointment with
        # this doctor — gate gaming of reviews against random doctors.
        consulted = Appointment.objects.filter(
            patient=patient, doctor_id=doctor_id, status='COMPLETED',
        ).exists()
        if not consulted:
            messages.error(
                request,
                'You can only review a doctor you have consulted.',
            )
            return redirect('patient_dashboard')

        Review.objects.create(
            patient=patient,
            doctor_id=doctor_id,
            rating=form.cleaned_data['rating'],
            review_text=form.cleaned_data['review_text'],
        )
        messages.success(request, 'Thanks — your review has been recorded.')
        return redirect('patient_dashboard')


@method_decorator(require_POST, name='dispatch')
class ComplaintView(PatientRequiredMixin, View):
    """File a complaint."""

    def post(self, request):
        form = ComplaintForm(request.POST)
        if not form.is_valid():
            for errs in form.errors.values():
                for err in errs:
                    messages.error(request, err)
            return redirect('patient_dashboard')

        Complaint.objects.create(
            patient=request.user.patient_profile,
            complaint_text=form.cleaned_data['complaint_text'],
        )
        messages.success(request, 'Complaint submitted. An admin will review it shortly.')
        return redirect('patient_dashboard')


@method_decorator(require_POST, name='dispatch')
class FeedbackView(PatientRequiredMixin, View):
    """Send platform feedback."""

    def post(self, request):
        form = FeedbackForm(request.POST)
        if not form.is_valid():
            for errs in form.errors.values():
                for err in errs:
                    messages.error(request, err)
            return redirect('patient_dashboard')

        Feedback.objects.create(
            patient=request.user.patient_profile,
            feedback_text=form.cleaned_data['feedback_text'],
        )
        messages.success(request, 'Thanks for the feedback!')
        return redirect('patient_dashboard')


# ---------------------------------------------------------------------------
# CANCEL APPOINTMENT
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class CancelAppointmentView(PatientRequiredMixin, View):
    """Cancel a pending or confirmed appointment owned by the patient."""

    def post(self, request, appointment_id: int):
        patient = request.user.patient_profile
        appointment = get_object_or_404(
            Appointment, appointment_id=appointment_id, patient=patient,
        )
        if appointment.status not in ('PENDING', 'CONFIRMED'):
            messages.error(request, 'This appointment cannot be cancelled.')
            return redirect('patient_dashboard')

        with transaction.atomic():
            appointment.status = 'CANCELLED'
            appointment.save(update_fields=['status'])
            # Also flag any pending invoice as REFUNDED for clean ledger trail.
            Payment.objects.filter(
                appointment=appointment, status='PENDING',
            ).update(status='REFUNDED')

        messages.success(request, 'Appointment cancelled.')
        return redirect('patient_dashboard')


# ---------------------------------------------------------------------------
# EHR VAULT
# ---------------------------------------------------------------------------

class EHRVaultView(PatientRequiredMixin, View):
    """Printable chronological timeline of the patient's own EHR records."""

    template_name = 'patient/ehr_vault.html'

    def get(self, request):
        patient = request.user.patient_profile
        ehr_records = (
            E_Health_Record.objects.filter(patient=patient)
            .select_related('doctor', 'appointment')
            .order_by('-appointment__appointment_date')
        )
        context = {
            'patient': patient,
            'ehr_records': ehr_records,
            'record_count': ehr_records.count(),
        }
        return render(request, self.template_name, context)
