"""
Authentication Views — login, registration, logout.
=====================================================

Surface
-------
* ``LoginView``               – Unified login form with a segmented role
                                 selector (Patient / Doctor / Admin). The
                                 selected role is validated server-side
                                 against the actual ``user.role`` so a user
                                 cannot pivot to an admin dashboard by
                                 flipping a hidden field.
* ``RegisterPatientView``     – Patient self-signup with full sanitisation
                                 via ``PatientRegistrationForm``.
* ``RegisterDoctorView``      – Doctor application with full sanitisation
                                 via ``DoctorRegistrationForm``. Created in
                                 ``PENDING`` state — admin must approve.
* ``LogoutView``              – Session termination + redirect to login.

Security
--------
* Passwords are stored via ``set_password`` so they flow through the
  password hashers configured in ``settings.PASSWORD_HASHERS`` (Argon2
  first, then BCrypt). They are never written in plain text.
* Both registration views wrap user + profile creation in a single
  ``transaction.atomic()`` so an error in the second step rolls back the
  user row — there is no orphaned ``User`` record left in the DB.
* CSRF is handled by Django's ``CsrfViewMiddleware``; no view bypasses it.
* The login flow refuses to authenticate doctors that are still in
  ``PENDING`` or ``REJECTED`` approval state, with a clear message.
"""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from clinic_app.forms import (
    DoctorRegistrationForm,
    LoginForm,
    PatientRegistrationForm,
)
from clinic_app.models import Doctor, Patient, Specialization

User = get_user_model()


# ---------------------------------------------------------------------------
# LOGIN
# ---------------------------------------------------------------------------

class LoginView(View):
    """Unified login with a segmented role tab and post-auth role check."""

    template_name = 'auth/login.html'

    def get(self, request):
        if request.user.is_authenticated:
            return self._redirect_by_role(request.user)
        return render(
            request,
            self.template_name,
            {'selected_role': request.GET.get('role', 'PATIENT').upper()},
        )

    @method_decorator(csrf_protect)
    def post(self, request):
        form = LoginForm(request.POST)
        if not form.is_valid():
            for errs in form.errors.values():
                for err in errs:
                    messages.error(request, err)
            return render(
                request,
                self.template_name,
                {'selected_role': request.POST.get('role', 'PATIENT').upper()},
            )

        username = form.cleaned_data['username']
        password = form.cleaned_data['password']
        selected_role = form.cleaned_data['role']

        user = authenticate(request, username=username, password=password)
        if user is None:
            messages.error(request, 'Invalid credentials. Please try again.')
            return render(
                request,
                self.template_name,
                {'selected_role': selected_role},
            )

        # Cross-role guard: the role tab the user picked MUST match their
        # account's role. This prevents a patient hitting the Admin tab and
        # being sent to /admin even if their credentials authenticate.
        if user.role != selected_role:
            messages.error(
                request,
                f'This account is registered as a {user.get_role_display()}. '
                f'Please switch the role tab to continue.',
            )
            return render(
                request,
                self.template_name,
                {'selected_role': selected_role},
            )

        # Doctor approval gate.
        if user.role == 'DOCTOR':
            try:
                profile = user.doctor_profile
            except Doctor.DoesNotExist:
                messages.error(request, 'Doctor profile not found.')
                return render(
                    request,
                    self.template_name,
                    {'selected_role': selected_role},
                )
            if profile.approval_status == 'PENDING':
                messages.warning(
                    request,
                    'Your account is pending administrator approval.',
                )
                return render(
                    request,
                    self.template_name,
                    {'selected_role': selected_role},
                )
            if profile.approval_status == 'REJECTED':
                messages.error(
                    request,
                    'Your registration was rejected. Please contact administration.',
                )
                return render(
                    request,
                    self.template_name,
                    {'selected_role': selected_role},
                )

        login(request, user)
        messages.success(
            request,
            f'Welcome back, {user.get_full_name() or user.username}.',
        )
        return self._redirect_by_role(user)

    @staticmethod
    def _redirect_by_role(user):
        if user.role == 'ADMIN':
            return redirect('admin_dashboard')
        if user.role == 'DOCTOR':
            return redirect('doctor_dashboard')
        if user.role == 'PATIENT':
            return redirect('patient_dashboard')
        return redirect('login')


# ---------------------------------------------------------------------------
# PATIENT REGISTRATION
# ---------------------------------------------------------------------------

class RegisterPatientView(View):
    """Patient self-signup."""

    template_name = 'auth/register_patient.html'

    def get(self, request):
        if request.user.is_authenticated:
            return redirect('home')
        return render(request, self.template_name)

    @method_decorator(csrf_protect)
    def post(self, request):
        form = PatientRegistrationForm(request.POST)
        if not form.is_valid():
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f'{field}: {err}')
            return render(request, self.template_name, {'form_data': request.POST})

        try:
            with transaction.atomic():
                user = User(
                    username=form.cleaned_data['username'],
                    email=form.cleaned_data['email'],
                    first_name=form.cleaned_data.get('first_name', ''),
                    last_name=form.cleaned_data.get('last_name', ''),
                    role='PATIENT',
                )
                # set_password runs the configured PASSWORD_HASHERS (Argon2).
                user.set_password(form.cleaned_data['password'])
                user.save()

                Patient.objects.create(
                    user=user,
                    user_email=form.cleaned_data['email'],
                    house_name=form.cleaned_data['house_name'],
                    place=form.cleaned_data['place'],
                    pin=form.cleaned_data['pin'],
                    post=form.cleaned_data['post'],
                    user_phone=form.cleaned_data['phone'],
                )
        except Exception as exc:  # noqa: BLE001 — final safety net
            messages.error(request, f'Registration failed: {exc}')
            return render(request, self.template_name, {'form_data': request.POST})

        messages.success(
            request,
            'Account created. Please sign in to start booking consultations.',
        )
        return redirect('login')


# ---------------------------------------------------------------------------
# DOCTOR REGISTRATION
# ---------------------------------------------------------------------------

class RegisterDoctorView(View):
    """Doctor application — created PENDING, awaits admin approval."""

    template_name = 'auth/register_doctor.html'

    DEFAULT_SPECIALISATIONS = [
        'General Medicine', 'Cardiology', 'Dermatology', 'Orthopedics',
        'Pediatrics', 'Neurology', 'Ophthalmology', 'ENT',
        'Psychiatry', 'Gynecology', 'Urology', 'Oncology',
    ]

    def get(self, request):
        if request.user.is_authenticated:
            return redirect('home')
        return render(
            request,
            self.template_name,
            {'specializations': self._specialisations()},
        )

    @method_decorator(csrf_protect)
    def post(self, request):
        form = DoctorRegistrationForm(request.POST)
        if not form.is_valid():
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f'{field}: {err}')
            return render(
                request,
                self.template_name,
                {
                    'specializations': self._specialisations(),
                    'form_data': request.POST,
                },
            )

        try:
            with transaction.atomic():
                doctor_name = form.cleaned_data['doctor_name']
                first, _, last = doctor_name.partition(' ')
                user = User(
                    username=form.cleaned_data['username'],
                    email=form.cleaned_data['email'],
                    first_name=first,
                    last_name=last,
                    role='DOCTOR',
                )
                user.set_password(form.cleaned_data['password'])
                user.save()

                Doctor.objects.create(
                    user=user,
                    doctor_name=doctor_name,
                    specialization=form.cleaned_data['specialization'],
                    consultation_fee=form.cleaned_data['consultation_fee'],
                    registration_number=form.cleaned_data['registration_number'],
                    approval_status=Doctor.Approval.PENDING,
                )
        except Exception as exc:  # noqa: BLE001 — final safety net
            messages.error(request, f'Registration failed: {exc}')
            return render(
                request,
                self.template_name,
                {
                    'specializations': self._specialisations(),
                    'form_data': request.POST,
                },
            )

        messages.success(
            request,
            'Application submitted. Your account is pending administrator '
            'approval. You will be notified once activated.',
        )
        return redirect('login')

    def _specialisations(self):
        active = list(
            Specialization.objects.filter(is_active=True)
            .values_list('name', flat=True),
        )
        return active or self.DEFAULT_SPECIALISATIONS


# ---------------------------------------------------------------------------
# LOGOUT
# ---------------------------------------------------------------------------

@method_decorator(require_POST, name='dispatch')
class LogoutView(View):
    """POST-only logout — protects against CSRF-driven session termination."""

    def post(self, request):
        logout(request)
        messages.info(request, 'You have been signed out.')
        return redirect('login')


# Some browsers and older flows trigger logout via a plain ``GET``. Provide a
# tiny GET shim that just renders the login page after wiping the session,
# but use a separate, idempotent path so we don't weaken the POST endpoint.

class LogoutGetView(View):
    """Idempotent GET-based logout fallback (used by sidebar link)."""

    def get(self, request):
        if request.user.is_authenticated:
            logout(request)
            messages.info(request, 'You have been signed out.')
        return redirect('login')
