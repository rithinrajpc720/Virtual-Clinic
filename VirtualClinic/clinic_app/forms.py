"""
Virtual Clinic — Form Layer
============================
Server-side validation, sanitization, and binding logic for every
write-side request in the system.

This module is the *second* layer of validation (the first being the
client-side JavaScript in templates and the third being the model field
validators / DB constraints). Every clean_<field>() override is responsible
for two things:

1. Reject malformed or hostile input *before* it reaches the database.
2. Strip whitespace and HTML to neutralise XSS vectors when the value
   will eventually be rendered in another user's browser.
"""
from __future__ import annotations

import re
from datetime import datetime
from html import escape

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import (
    Appointment,
    Complaint,
    Doctor,
    E_Health_Record,
    Feedback,
    Patient,
    Review,
    Schedule,
    Specialization,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Pre-compiled regexes used for inline server-side validation. These mirror
# the regex patterns the client-side JS validators use, so the same rules
# apply on both sides.
# ---------------------------------------------------------------------------

EMAIL_RE = re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')
PASSWORD_RE = re.compile(
    r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,}$'
)  # ≥8 chars, ≥1 lower, ≥1 upper, ≥1 digit
PHONE_RE = re.compile(r'^[6-9]\d{9}$')
PIN_RE = re.compile(r'^\d{6}$')
USERNAME_RE = re.compile(r'^[A-Za-z0-9_.\-]{3,30}$')
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'\-]{1,59}$")
SAFE_TEXT_RE = re.compile(r'<\s*(script|iframe|object|embed)\b', re.IGNORECASE)


# ---------------------------------------------------------------------------
# Sanitisation helper
# ---------------------------------------------------------------------------

def sanitize_free_text(value: str, *, max_length: int) -> str:
    """
    Best-effort sanitisation for free-text fields.

    * Trims surrounding whitespace.
    * Rejects values that contain raw <script>, <iframe>, <object>, or
      <embed> tags (these have no place in plain-text feedback / complaints).
    * HTML-escapes the remainder so it is safe to render directly in
      templates without using ``|safe``.
    * Caps the length defensively (mirrors the DB ``max_length``).
    """
    if value is None:
        return ''
    cleaned = str(value).strip()
    if not cleaned:
        return ''
    if SAFE_TEXT_RE.search(cleaned):
        raise ValidationError('HTML script/iframe content is not allowed.')
    if len(cleaned) > max_length:
        raise ValidationError(f'Input may not exceed {max_length} characters.')
    return escape(cleaned)


# ===========================================================================
#  AUTHENTICATION
# ===========================================================================

class LoginForm(forms.Form):
    """Lightweight credential-capture form used by ``LoginView``."""

    ROLE_CHOICES = [
        ('PATIENT', 'Patient'),
        ('DOCTOR', 'Doctor'),
        ('ADMIN', 'Admin'),
    ]

    username = forms.CharField(max_length=30)
    password = forms.CharField(max_length=128, widget=forms.PasswordInput)
    role = forms.ChoiceField(choices=ROLE_CHOICES)

    def clean_username(self) -> str:
        value = self.cleaned_data['username'].strip()
        if not USERNAME_RE.match(value):
            raise ValidationError('Invalid username format.')
        return value

    def clean_password(self) -> str:
        # We deliberately do NOT enforce strength rules at login — only at
        # registration. We just guard against absurdly long inputs.
        value = self.cleaned_data['password']
        if len(value) > 128:
            raise ValidationError('Password is too long.')
        return value


class _BaseRegistrationForm(forms.Form):
    """Common credential rules shared between patient + doctor registration."""

    username = forms.CharField(max_length=30)
    email = forms.EmailField(max_length=120)
    password = forms.CharField(max_length=128)
    confirm_password = forms.CharField(max_length=128)

    # ---------- credential cleaners ----------

    def clean_username(self) -> str:
        username = self.cleaned_data['username'].strip()
        if not USERNAME_RE.match(username):
            raise ValidationError(
                'Username must be 3–30 characters using letters, '
                'digits, dot, dash, or underscore.'
            )
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('This username is already taken.')
        return username

    def clean_email(self) -> str:
        email = self.cleaned_data['email'].strip().lower()
        if not EMAIL_RE.match(email):
            raise ValidationError('Please enter a valid email address.')
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('This email is already registered.')
        return email

    def clean_password(self) -> str:
        password = self.cleaned_data['password']
        if not PASSWORD_RE.match(password):
            raise ValidationError(
                'Password must be at least 8 characters and include '
                'at least one uppercase letter, one lowercase letter, '
                'and one digit.'
            )
        return password

    def clean(self):
        cleaned = super().clean()
        pw = cleaned.get('password')
        cpw = cleaned.get('confirm_password')
        if pw and cpw and pw != cpw:
            self.add_error('confirm_password', 'Passwords do not match.')
        return cleaned


class PatientRegistrationForm(_BaseRegistrationForm):
    """Extends the credential form with patient-only demographic fields."""

    first_name = forms.CharField(max_length=30, required=False)
    last_name = forms.CharField(max_length=30, required=False)
    phone = forms.CharField(max_length=10)
    house_name = forms.CharField(max_length=120)
    place = forms.CharField(max_length=120)
    pin = forms.CharField(max_length=6)
    post = forms.CharField(max_length=120)

    def clean_first_name(self) -> str:
        value = self.cleaned_data.get('first_name', '').strip()
        if value and not NAME_RE.match(value):
            raise ValidationError('First name contains invalid characters.')
        return value

    def clean_last_name(self) -> str:
        value = self.cleaned_data.get('last_name', '').strip()
        if value and not NAME_RE.match(value):
            raise ValidationError('Last name contains invalid characters.')
        return value

    def clean_phone(self) -> str:
        phone = self.cleaned_data['phone'].strip()
        if not PHONE_RE.match(phone):
            raise ValidationError(
                'Phone must be exactly 10 digits and start with 6, 7, 8, or 9.'
            )
        if Patient.objects.filter(user_phone=phone).exists():
            raise ValidationError('This phone number is already registered.')
        return phone

    def clean_pin(self) -> str:
        pin = self.cleaned_data['pin'].strip()
        if not PIN_RE.match(pin):
            raise ValidationError('PIN must be exactly 6 digits.')
        return pin

    def clean_house_name(self) -> str:
        return sanitize_free_text(self.cleaned_data['house_name'], max_length=120)

    def clean_place(self) -> str:
        return sanitize_free_text(self.cleaned_data['place'], max_length=120)

    def clean_post(self) -> str:
        return sanitize_free_text(self.cleaned_data['post'], max_length=120)


class DoctorRegistrationForm(_BaseRegistrationForm):
    """Extends the credential form with doctor-only practice fields."""

    doctor_name = forms.CharField(max_length=120)
    specialization = forms.CharField(max_length=80)
    consultation_fee = forms.IntegerField(min_value=1)
    registration_number = forms.CharField(max_length=40)

    def clean_doctor_name(self) -> str:
        value = self.cleaned_data['doctor_name'].strip()
        if not NAME_RE.match(value):
            raise ValidationError(
                'Doctor name must contain only letters, spaces, hyphens, '
                'apostrophes, or periods.'
            )
        return value

    def clean_specialization(self) -> str:
        value = self.cleaned_data['specialization'].strip()
        if not value:
            raise ValidationError('Please select a specialization.')
        if len(value) > 80:
            raise ValidationError('Specialization is too long.')
        return value

    def clean_consultation_fee(self) -> int:
        fee = self.cleaned_data['consultation_fee']
        if fee is None or fee <= 0:
            raise ValidationError('Consultation fee must be a positive integer.')
        if fee > 10_00_000:  # 10 lakh INR sanity ceiling
            raise ValidationError('Consultation fee is unreasonably high.')
        return fee

    def clean_registration_number(self) -> str:
        value = self.cleaned_data['registration_number'].strip()
        if not re.match(r'^[A-Za-z0-9\-/]{4,40}$', value):
            raise ValidationError(
                'Registration number must be 4–40 alphanumeric '
                'characters (may include "-" or "/").'
            )
        if Doctor.objects.filter(registration_number__iexact=value).exists():
            raise ValidationError('This registration number is already on file.')
        return value


# ===========================================================================
#  DOCTOR — schedule, appointment status, EHR
# ===========================================================================

class ScheduleForm(forms.ModelForm):
    """Add a single availability slot for the logged-in doctor."""

    class Meta:
        model = Schedule
        fields = ['available_date', 'start_time', 'end_time']
        widgets = {
            'available_date': forms.DateInput(attrs={'type': 'date'}),
            'start_time': forms.TimeInput(attrs={'type': 'time'}),
            'end_time': forms.TimeInput(attrs={'type': 'time'}),
        }

    def clean_available_date(self):
        d = self.cleaned_data['available_date']
        if d < timezone.localdate():
            raise ValidationError('Cannot schedule availability for a past date.')
        return d

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('start_time')
        end = cleaned.get('end_time')
        if start and end and end <= start:
            self.add_error('end_time', 'End time must be strictly after start time.')
        return cleaned


class AppointmentStatusForm(forms.Form):
    """Doctor-side state-transition form."""

    APPROVED_TRANSITIONS = {
        'PENDING': {'CONFIRMED', 'CANCELLED'},
        'CONFIRMED': {'COMPLETED', 'CANCELLED'},
    }

    status = forms.ChoiceField(choices=Appointment.Status.choices)

    def __init__(self, *args, current_status: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_status = current_status

    def clean_status(self) -> str:
        new = self.cleaned_data['status']
        allowed = self.APPROVED_TRANSITIONS.get(self.current_status, set())
        if new not in allowed:
            raise ValidationError(
                f'Cannot transition from {self.current_status} to {new}.'
            )
        return new


class EHRForm(forms.ModelForm):
    """EHR write/update form with text sanitisation."""

    appointment_id = forms.IntegerField(min_value=1)

    class Meta:
        model = E_Health_Record
        fields = ['diagnosis', 'prescription']
        widgets = {
            'diagnosis': forms.Textarea(attrs={'rows': 6}),
            'prescription': forms.Textarea(attrs={'rows': 6}),
        }

    def clean_diagnosis(self) -> str:
        value = self.cleaned_data['diagnosis'].strip()
        if len(value) < 5:
            raise ValidationError('Diagnosis must be at least 5 characters.')
        # Allow newlines but strip dangerous tags.
        if SAFE_TEXT_RE.search(value):
            raise ValidationError('HTML script/iframe content is not allowed.')
        if len(value) > 5000:
            raise ValidationError('Diagnosis is too long (max 5000 chars).')
        return escape(value)

    def clean_prescription(self) -> str:
        value = self.cleaned_data['prescription'].strip()
        if len(value) < 5:
            raise ValidationError('Prescription must be at least 5 characters.')
        if SAFE_TEXT_RE.search(value):
            raise ValidationError('HTML script/iframe content is not allowed.')
        if len(value) > 5000:
            raise ValidationError('Prescription is too long (max 5000 chars).')
        return escape(value)


# ===========================================================================
#  PATIENT — booking, review, complaint, feedback
# ===========================================================================

class BookingForm(forms.Form):
    """Schedule-slot selection. Heavy lifting (atomic + select_for_update)
    happens in the view, but date/slot existence is validated here."""

    schedule_id = forms.IntegerField(min_value=1)

    def clean_schedule_id(self) -> int:
        sid = self.cleaned_data['schedule_id']
        try:
            schedule = Schedule.objects.select_related('doctor').get(pk=sid)
        except Schedule.DoesNotExist as exc:
            raise ValidationError('Selected slot does not exist.') from exc

        if not schedule.doctor.is_approved:
            raise ValidationError('This doctor is not currently active.')

        # Date bound check — past dates / past times are not bookable.
        now = timezone.localtime()
        slot_dt = datetime.combine(schedule.available_date, schedule.start_time)
        slot_dt = timezone.make_aware(slot_dt, timezone=now.tzinfo)
        if slot_dt < now:
            raise ValidationError('You cannot book a slot in the past.')

        return sid


class ReviewForm(forms.ModelForm):
    """Patient review of a treating doctor."""

    doctor_id = forms.IntegerField(min_value=1)

    class Meta:
        model = Review
        fields = ['rating', 'review_text']
        widgets = {
            'rating': forms.NumberInput(attrs={'min': 1, 'max': 5}),
            'review_text': forms.Textarea(attrs={'rows': 3}),
        }

    def clean_rating(self) -> int:
        rating = self.cleaned_data['rating']
        if rating is None or rating < 1 or rating > 5:
            raise ValidationError('Rating must be between 1 and 5.')
        return int(rating)

    def clean_review_text(self) -> str:
        return sanitize_free_text(self.cleaned_data['review_text'], max_length=500)

    def clean_doctor_id(self) -> int:
        did = self.cleaned_data['doctor_id']
        if not Doctor.objects.filter(pk=did, approval_status='APPROVED').exists():
            raise ValidationError('Doctor not found or not active.')
        return did


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ['complaint_text']
        widgets = {'complaint_text': forms.Textarea(attrs={'rows': 3})}

    def clean_complaint_text(self) -> str:
        return sanitize_free_text(self.cleaned_data['complaint_text'], max_length=500)


class FeedbackForm(forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ['feedback_text']
        widgets = {'feedback_text': forms.Textarea(attrs={'rows': 3})}

    def clean_feedback_text(self) -> str:
        return sanitize_free_text(self.cleaned_data['feedback_text'], max_length=500)


# ===========================================================================
#  ADMIN — complaint reply, specialization CRUD
# ===========================================================================

class ComplaintReplyForm(forms.Form):
    """Admin reply to a patient complaint."""

    reply_text = forms.CharField(max_length=500, widget=forms.Textarea(attrs={'rows': 3}))

    def clean_reply_text(self) -> str:
        return sanitize_free_text(self.cleaned_data['reply_text'], max_length=500)


class SpecializationForm(forms.ModelForm):
    class Meta:
        model = Specialization
        fields = ['name', 'description', 'is_active']

    def clean_name(self) -> str:
        name = self.cleaned_data['name'].strip()
        if len(name) < 2:
            raise ValidationError('Specialization name is too short.')
        qs = Specialization.objects.filter(name__iexact=name)
        # When editing, exclude the current instance from the duplicate check.
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('This specialization already exists.')
        return name

    def clean_description(self) -> str:
        return sanitize_free_text(
            self.cleaned_data.get('description', ''),
            max_length=255,
        )
