"""
Authentication Views - Multi-tenant Login, Registration & Logout Engine
========================================================================
Handles custom role-based registration for Doctors and Patients,
multi-tenant login routing, and secure session termination.
"""
from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.views import View
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect

from clinic_app.models import User, Patient, Doctor


class LoginView(View):
    """Multi-tenant login with role-based dashboard routing."""

    template_name = 'auth/login.html'

    def get(self, request):
        if request.user.is_authenticated:
            return self._redirect_by_role(request.user)
        return render(request, self.template_name)

    @method_decorator(csrf_protect)
    def post(self, request):
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        if not username or not password:
            messages.error(request, 'Please provide both username and password.')
            return render(request, self.template_name)

        user = authenticate(request, username=username, password=password)

        if user is not None:
            # Check if doctor is approved
            if user.role == 'DOCTOR':
                try:
                    doctor_profile = user.doctor_profile
                    if doctor_profile.approval_status == 'PENDING':
                        messages.warning(
                            request,
                            'Your account is pending admin approval. Please wait for verification.'
                        )
                        return render(request, self.template_name)
                    elif doctor_profile.approval_status == 'REJECTED':
                        messages.error(
                            request,
                            'Your registration has been rejected. Please contact administration.'
                        )
                        return render(request, self.template_name)
                except Doctor.DoesNotExist:
                    messages.error(request, 'Doctor profile not found.')
                    return render(request, self.template_name)

            login(request, user)
            messages.success(request, f'Welcome back, {user.get_full_name() or user.username}!')
            return self._redirect_by_role(user)
        else:
            messages.error(request, 'Invalid credentials. Please check your username and password.')
            return render(request, self.template_name)

    def _redirect_by_role(self, user):
        """Route authenticated user to their role-specific dashboard."""
        if user.role == 'ADMIN':
            return redirect('admin_dashboard')
        elif user.role == 'DOCTOR':
            return redirect('doctor_dashboard')
        elif user.role == 'PATIENT':
            return redirect('patient_dashboard')
        return redirect('login')


class RegisterPatientView(View):
    """Patient registration with profile creation."""

    template_name = 'auth/register_patient.html'

    def get(self, request):
        if request.user.is_authenticated:
            return redirect('home')
        return render(request, self.template_name)

    @method_decorator(csrf_protect)
    def post(self, request):
        # Extract form data
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        house_name = request.POST.get('house_name', '').strip()
        place = request.POST.get('place', '').strip()
        pin = request.POST.get('pin', '').strip()
        post = request.POST.get('post', '').strip()

        # Validation
        errors = self._validate_registration(
            username, password, confirm_password, email, phone, pin
        )
        if errors:
            for error in errors:
                messages.error(request, error)
            return render(request, self.template_name)

        try:
            # Create User
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=first_name,
                last_name=last_name,
                email=email,
                role='PATIENT'
            )

            # Create Patient Profile
            Patient.objects.create(
                user=user,
                user_email=email,
                house_name=house_name,
                place=place,
                pin=int(pin),
                post=post,
                user_phone=int(phone)
            )

            messages.success(
                request,
                'Registration successful! You can now log in to your account.'
            )
            return redirect('login')

        except Exception as e:
            messages.error(request, f'Registration failed: {str(e)}')
            return render(request, self.template_name)

    def _validate_registration(self, username, password, confirm_password, email, phone, pin):
        """Validate registration form data."""
        errors = []

        if not all([username, password, confirm_password, email]):
            errors.append('All required fields must be filled.')

        if password != confirm_password:
            errors.append('Passwords do not match.')

        if len(password) < 6:
            errors.append('Password must be at least 6 characters.')

        if User.objects.filter(username=username).exists():
            errors.append('Username already taken. Please choose another.')

        if User.objects.filter(email=email).exists():
            errors.append('Email is already registered.')

        if phone and not phone.isdigit():
            errors.append('Phone number must contain only digits.')

        if pin and not pin.isdigit():
            errors.append('PIN code must contain only digits.')

        return errors


class RegisterDoctorView(View):
    """Doctor registration with profile creation and pending approval status."""

    template_name = 'auth/register_doctor.html'

    def get(self, request):
        if request.user.is_authenticated:
            return redirect('home')
        return render(request, self.template_name)

    @method_decorator(csrf_protect)
    def post(self, request):
        # Extract form data
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()
        doctor_name = request.POST.get('doctor_name', '').strip()
        email = request.POST.get('email', '').strip()
        specialization = request.POST.get('specialization', '').strip()
        consultation_fee = request.POST.get('consultation_fee', '').strip()

        # Validation
        errors = self._validate_registration(
            username, password, confirm_password, email, consultation_fee
        )
        if errors:
            for error in errors:
                messages.error(request, error)
            return render(request, self.template_name)

        try:
            # Create User
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=doctor_name.split(' ')[0] if doctor_name else '',
                last_name=' '.join(doctor_name.split(' ')[1:]) if doctor_name else '',
                email=email,
                role='DOCTOR'
            )

            # Create Doctor Profile with PENDING status
            Doctor.objects.create(
                user=user,
                doctor_name=doctor_name,
                specialization=specialization,
                consultation_fee=int(consultation_fee),
                approval_status='PENDING'
            )

            messages.success(
                request,
                'Registration submitted successfully! Your account is pending admin verification. '
                'You will be able to log in once approved.'
            )
            return redirect('login')

        except Exception as e:
            messages.error(request, f'Registration failed: {str(e)}')
            return render(request, self.template_name)

    def _validate_registration(self, username, password, confirm_password, email, fee):
        """Validate doctor registration form data."""
        errors = []

        if not all([username, password, confirm_password, email]):
            errors.append('All required fields must be filled.')

        if password != confirm_password:
            errors.append('Passwords do not match.')

        if len(password) < 6:
            errors.append('Password must be at least 6 characters.')

        if User.objects.filter(username=username).exists():
            errors.append('Username already taken. Please choose another.')

        if User.objects.filter(email=email).exists():
            errors.append('Email is already registered.')

        if fee and not fee.isdigit():
            errors.append('Consultation fee must be a valid number.')

        return errors


class LogoutView(View):
    """Secure session termination and cleanup."""

    def get(self, request):
        logout(request)
        messages.info(request, 'You have been logged out successfully.')
        return redirect('login')

    def post(self, request):
        logout(request)
        messages.info(request, 'You have been logged out successfully.')
        return redirect('login')
