"""
Admin Views — Operations command desk for the platform administrator.
======================================================================

Surface
-------
* ``AdminDashboardView``       – KPI strip, doctor vetting hub, specialisation
                                  config table, complaint queue, feedback stream.
* ``DoctorVerificationView``   – Approve / reject pending doctor registrations.
* ``ComplaintReplyView``       – Persist admin replies to patient complaints.
* ``SpecializationManagementView`` – CRUD over the specialisation reference table.

Security
--------
* All views inherit from ``AdminRequiredMixin`` which performs an authenticated
  + role check + bounces non-admin users to the login page with a flashed
  message.
* Every state-changing endpoint accepts only POST and goes through a
  ``ModelForm`` / ``Form`` (sanitisation + clean_<field>() chain).
* CSRF is enforced on the entire surface via Django middleware (no @csrf_exempt
  used anywhere in this module).
"""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_POST

from clinic_app.forms import ComplaintReplyForm, SpecializationForm
from clinic_app.models import (
    Appointment,
    Complaint,
    Doctor,
    Feedback,
    Patient,
    Payment,
    Review,
    Specialization,
)


# ---------------------------------------------------------------------------
# RBAC MIXIN
# ---------------------------------------------------------------------------

class AdminRequiredMixin(LoginRequiredMixin):
    """
    Allow only authenticated users with ``role == ADMIN`` past this point.

    Patients and doctors who happen to have a session cookie but no admin
    role are bounced back to the login page with an informative flash —
    they cannot reach any admin URL even by typing it directly.
    """

    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please sign in to access the admin panel.')
            return redirect(self.login_url)
        if request.user.role != 'ADMIN':
            messages.error(request, 'Access denied. Administrator privileges required.')
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------

class AdminDashboardView(AdminRequiredMixin, View):
    """
    Top-level admin command desk. Aggregates all KPIs and assembles the
    payloads used by the Doctor Vetting Hub, Specializations table,
    Complaint queue, and Feedback stream.
    """

    template_name = 'admin/dashboard.html'

    def get(self, request):
        # ---- KPI counters ----
        total_doctors = Doctor.objects.count()
        approved_doctors = Doctor.objects.filter(approval_status='APPROVED').count()
        pending_doctors = Doctor.objects.filter(approval_status='PENDING').count()
        rejected_doctors = Doctor.objects.filter(approval_status='REJECTED').count()
        total_patients = Patient.objects.count()
        total_appointments = Appointment.objects.count()
        pending_appointments = Appointment.objects.filter(status='PENDING').count()
        completed_appointments = Appointment.objects.filter(status='COMPLETED').count()
        total_payments = Payment.objects.count()
        revenue_paid = Payment.objects.filter(status='PAID').aggregate(
            total=Count('payment_id'),
        )

        # ---- Doctor specialisation distribution (only approved doctors) ----
        specialization_distribution = (
            Doctor.objects.filter(approval_status='APPROVED')
            .values('specialization')
            .annotate(count=Count('doctor_id'))
            .order_by('-count')
        )

        # ---- Doctor Vetting Hub ----
        pending_verifications = (
            Doctor.objects.filter(approval_status='PENDING')
            .select_related('user')
            .order_by('user__date_joined')
        )

        # ---- Open complaint queue ----
        open_complaints = (
            Complaint.objects.filter(reply_text__isnull=True)
            .select_related('patient__user')
            .order_by('-complaint_date')[:25]
        )
        open_complaints_count = Complaint.objects.filter(
            Q(reply_text__isnull=True) | Q(reply_text=''),
        ).count()

        # ---- Recent feedback stream ----
        recent_feedback = (
            Feedback.objects.select_related('patient__user')
            .order_by('-feedback_date')[:12]
        )

        # ---- Active specialisation reference table ----
        active_specializations = Specialization.objects.all().order_by('name')

        context = {
            'total_doctors': total_doctors,
            'approved_doctors': approved_doctors,
            'pending_doctors': pending_doctors,
            'rejected_doctors': rejected_doctors,
            'total_patients': total_patients,
            'total_appointments': total_appointments,
            'pending_appointments': pending_appointments,
            'completed_appointments': completed_appointments,
            'total_payments': total_payments,
            'revenue_paid': revenue_paid,
            'specializations': specialization_distribution,
            'active_specializations': active_specializations,
            'pending_verifications': pending_verifications,
            'open_complaints': open_complaints,
            'open_complaints_count': open_complaints_count,
            'recent_feedback': recent_feedback,
        }
        return render(request, self.template_name, context)


# ---------------------------------------------------------------------------
# DOCTOR VERIFICATION
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class DoctorVerificationView(AdminRequiredMixin, View):
    """
    Approve or reject a pending doctor registration.

    Accepts a single ``action`` POST field with values ``approve`` or
    ``reject``. Any other value is rejected with a flashed error.
    """

    def post(self, request, doctor_id: int):
        action = request.POST.get('action', '').strip().lower()
        doctor = get_object_or_404(Doctor, doctor_id=doctor_id)

        if action == 'approve':
            doctor.approval_status = Doctor.Approval.APPROVED
            doctor.save(update_fields=['approval_status'])
            messages.success(
                request,
                f'Dr. {doctor.doctor_name} has been approved and can now sign in.',
            )
        elif action == 'reject':
            doctor.approval_status = Doctor.Approval.REJECTED
            doctor.save(update_fields=['approval_status'])
            messages.warning(
                request,
                f'Dr. {doctor.doctor_name} registration has been rejected.',
            )
        else:
            messages.error(request, 'Invalid verification action.')

        return redirect('admin_dashboard')


# ---------------------------------------------------------------------------
# COMPLAINT REPLY (modal-driven)
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class ComplaintReplyView(AdminRequiredMixin, View):
    """Persist an admin reply against a patient complaint."""

    def post(self, request, complaint_id: int):
        complaint = get_object_or_404(Complaint, complaint_id=complaint_id)
        form = ComplaintReplyForm(request.POST)
        if not form.is_valid():
            for err in form.errors.get('reply_text', []):
                messages.error(request, err)
            return redirect('admin_dashboard')

        complaint.reply_text = form.cleaned_data['reply_text']
        complaint.save(update_fields=['reply_text'])
        messages.success(request, 'Reply sent to the patient successfully.')
        return redirect('admin_dashboard')


# ---------------------------------------------------------------------------
# SPECIALIZATION CRUD
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class SpecializationManagementView(AdminRequiredMixin, View):
    """
    CRUD endpoint for the ``Specialization`` reference table.

    A single POST endpoint dispatches on the ``action`` form field. This
    keeps the admin surface flat and simple, while ``SpecializationForm``
    handles the validation chain for create / update.
    """

    ACTIONS = {'create', 'update', 'toggle', 'delete'}

    def post(self, request):
        action = request.POST.get('action', '').strip().lower()
        if action not in self.ACTIONS:
            messages.error(request, 'Unknown specialization action.')
            return redirect('admin_dashboard')

        if action == 'create':
            return self._create(request)
        if action == 'update':
            return self._update(request)
        if action == 'toggle':
            return self._toggle(request)
        return self._delete(request)

    # ---- handlers ----

    def _create(self, request):
        form = SpecializationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                f'Specialization "{form.cleaned_data["name"]}" added.',
            )
        else:
            self._flash_errors(request, form)
        return redirect('admin_dashboard')

    def _update(self, request):
        spec = get_object_or_404(
            Specialization,
            specialization_id=self._spec_id(request),
        )
        form = SpecializationForm(request.POST, instance=spec)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                f'Specialization "{form.cleaned_data["name"]}" updated.',
            )
        else:
            self._flash_errors(request, form)
        return redirect('admin_dashboard')

    def _toggle(self, request):
        spec = get_object_or_404(
            Specialization,
            specialization_id=self._spec_id(request),
        )
        spec.is_active = not spec.is_active
        spec.save(update_fields=['is_active'])
        state = 'activated' if spec.is_active else 'deactivated'
        messages.success(request, f'Specialization "{spec.name}" {state}.')
        return redirect('admin_dashboard')

    def _delete(self, request):
        spec = get_object_or_404(
            Specialization,
            specialization_id=self._spec_id(request),
        )
        name = spec.name
        spec.delete()
        messages.warning(request, f'Specialization "{name}" deleted.')
        return redirect('admin_dashboard')

    # ---- helpers ----

    @staticmethod
    def _spec_id(request) -> int:
        try:
            return int(request.POST.get('specialization_id', '0'))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _flash_errors(request, form) -> None:
        for field, errs in form.errors.items():
            for err in errs:
                messages.error(request, f'{field}: {err}')
