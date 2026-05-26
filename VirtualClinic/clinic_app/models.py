"""
Virtual Clinic — Database Schema Layer
=======================================
Strict, production-grade relational schema for all domain entities.

Design notes
------------
* Custom ``User`` model extends ``AbstractUser``. Passwords flow through
  Django's auth backend so they are automatically salted and hashed using
  the password hashers configured in ``settings.PASSWORD_HASHERS``
  (Argon2 first, BCrypt fallback).
* Numeric domain fields use ``PositiveIntegerField`` / ``PositiveSmallIntegerField``
  to forbid negative values at the DB layer.
* Rating uses a ``PositiveSmallIntegerField`` bound by ``MinValueValidator(1)``
  and ``MaxValueValidator(5)``.
* ``RegexValidator`` enforces 6-digit PIN and 10-digit Indian-format phone
  numbers (starting 6–9) at the model layer; forms add a second layer.
* ``Schedule`` has a ``CheckConstraint`` so ``end_time > start_time`` at the
  database level — even bypassing the form layer cannot violate this.
* All FK relations declare ``on_delete=CASCADE`` and an explicit
  ``related_name`` for clear reverse access.
"""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import CheckConstraint, Q, F


# ---------------------------------------------------------------------------
# Reusable validators
# ---------------------------------------------------------------------------

PHONE_REGEX = RegexValidator(
    regex=r'^[6-9]\d{9}$',
    message='Phone number must be exactly 10 digits and start with 6, 7, 8, or 9.',
)

PIN_REGEX = RegexValidator(
    regex=r'^\d{6}$',
    message='PIN code must be exactly 6 numeric digits.',
)

REGISTRATION_NUMBER_REGEX = RegexValidator(
    regex=r'^[A-Za-z0-9\-/]{4,40}$',
    message='Registration number must be 4–40 alphanumeric characters '
            '(may include "-" or "/").',
)


# ---------------------------------------------------------------------------
# 1. Login (custom User extending AbstractUser)
# ---------------------------------------------------------------------------

class User(AbstractUser):
    """
    Authentication anchor for every actor in the system.

    Maps to the conceptual ``Login`` model in the spec. Passwords are stored
    as one-way hashes (Argon2 by default — see ``settings.PASSWORD_HASHERS``).
    The ``role`` discriminator drives every RBAC decision in the views.
    """

    class Roles(models.TextChoices):
        ADMIN = 'ADMIN', 'Admin'
        DOCTOR = 'DOCTOR', 'Doctor'
        PATIENT = 'PATIENT', 'Patient'

    role = models.CharField(
        max_length=10,
        choices=Roles.choices,
        help_text='Determines which dashboard and capabilities the user gets.',
    )

    class Meta:
        db_table = 'users'
        verbose_name = 'User'
        verbose_name_plural = 'Users'
        indexes = [
            models.Index(fields=['role']),
            models.Index(fields=['email']),
        ]

    def __str__(self) -> str:
        return f'{self.username} ({self.get_role_display()})'

    # Convenience predicates used throughout templates and views.
    @property
    def is_admin(self) -> bool:
        return self.role == self.Roles.ADMIN

    @property
    def is_doctor(self) -> bool:
        return self.role == self.Roles.DOCTOR

    @property
    def is_patient(self) -> bool:
        return self.role == self.Roles.PATIENT


# ---------------------------------------------------------------------------
# 2. Patient
# ---------------------------------------------------------------------------

class Patient(models.Model):
    """Demographic profile for patient-role users."""

    patient_id = models.AutoField(primary_key=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='patient_profile',
    )
    user_email = models.EmailField(max_length=120)
    house_name = models.CharField(max_length=120)
    place = models.CharField(max_length=120)
    pin = models.CharField(max_length=6, validators=[PIN_REGEX])
    post = models.CharField(max_length=120)
    user_phone = models.CharField(max_length=10, validators=[PHONE_REGEX])

    class Meta:
        db_table = 'patients'
        verbose_name = 'Patient'
        verbose_name_plural = 'Patients'
        indexes = [models.Index(fields=['place'])]

    def __str__(self) -> str:
        return f'Patient: {self.user.get_full_name() or self.user.username}'


# ---------------------------------------------------------------------------
# 3. Doctor
# ---------------------------------------------------------------------------

class Doctor(models.Model):
    """Practitioner profile, gated by an admin-managed approval workflow."""

    class Approval(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'

    doctor_id = models.AutoField(primary_key=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='doctor_profile',
    )
    doctor_name = models.CharField(max_length=120)
    specialization = models.CharField(max_length=80)
    consultation_fee = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text='Strictly positive consultation fee in INR.',
    )
    registration_number = models.CharField(
        max_length=40,
        blank=True,
        default='',
        validators=[REGISTRATION_NUMBER_REGEX],
        help_text='Medical council registration number.',
    )
    approval_status = models.CharField(
        max_length=10,
        choices=Approval.choices,
        default=Approval.PENDING,
    )

    class Meta:
        db_table = 'doctors'
        verbose_name = 'Doctor'
        verbose_name_plural = 'Doctors'
        indexes = [
            models.Index(fields=['specialization']),
            models.Index(fields=['approval_status']),
        ]

    def __str__(self) -> str:
        return f'Dr. {self.doctor_name} ({self.specialization})'

    @property
    def is_approved(self) -> bool:
        return self.approval_status == self.Approval.APPROVED


# ---------------------------------------------------------------------------
# 4. Schedule
# ---------------------------------------------------------------------------

class Schedule(models.Model):
    """A single available time-window owned by one doctor."""

    schedule_id = models.AutoField(primary_key=True)
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='schedules',
    )
    available_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        db_table = 'schedules'
        verbose_name = 'Schedule'
        verbose_name_plural = 'Schedules'
        ordering = ['available_date', 'start_time']
        constraints = [
            CheckConstraint(
                check=Q(end_time__gt=F('start_time')),
                name='schedule_end_after_start',
            ),
        ]
        indexes = [
            models.Index(fields=['available_date']),
            models.Index(fields=['doctor', 'available_date']),
        ]

    def __str__(self) -> str:
        return (
            f'Dr. {self.doctor.doctor_name} | '
            f'{self.available_date} | '
            f'{self.start_time.strftime("%H:%M")}-{self.end_time.strftime("%H:%M")}'
        )


# ---------------------------------------------------------------------------
# 5. Appointment
# ---------------------------------------------------------------------------

class Appointment(models.Model):
    """A patient's reservation against a doctor's schedule slot."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        CONFIRMED = 'CONFIRMED', 'Confirmed'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    appointment_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='appointments',
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='appointments',
    )
    schedule = models.ForeignKey(
        Schedule,
        on_delete=models.CASCADE,
        related_name='linked_appointments',
    )
    appointment_date = models.DateTimeField()
    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.PENDING,
    )

    class Meta:
        db_table = 'appointments'
        verbose_name = 'Appointment'
        verbose_name_plural = 'Appointments'
        ordering = ['-appointment_date']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['doctor', 'status']),
            models.Index(fields=['patient', 'status']),
        ]
        # A schedule slot can only ever be tied to ONE active appointment.
        # We enforce uniqueness for non-cancelled rows at the DB level so the
        # booking transaction is correct even under race conditions.
        constraints = [
            models.UniqueConstraint(
                fields=['schedule'],
                condition=~Q(status='CANCELLED'),
                name='unique_active_appointment_per_schedule',
            ),
        ]

    def __str__(self) -> str:
        return (
            f'Appt #{self.appointment_id} | '
            f'{self.patient} → Dr. {self.doctor.doctor_name} | '
            f'{self.get_status_display()}'
        )


# ---------------------------------------------------------------------------
# 6. E-Health Record (EHR)
# ---------------------------------------------------------------------------

class E_Health_Record(models.Model):
    """Clinical findings tied to one specific completed appointment."""

    ehr_id = models.AutoField(primary_key=True)
    appointment = models.OneToOneField(
        Appointment,
        on_delete=models.CASCADE,
        related_name='ehr_record',
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='ehr_records',
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='ehr_records',
    )
    diagnosis = models.TextField()
    prescription = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'e_health_records'
        verbose_name = 'E-Health Record'
        verbose_name_plural = 'E-Health Records'
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f'EHR #{self.ehr_id} | Patient: {self.patient} | Dr. {self.doctor.doctor_name}'


# ---------------------------------------------------------------------------
# 7. Payment
# ---------------------------------------------------------------------------

class Payment(models.Model):
    """Invoice-style ledger entry for an appointment's consultation fee."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PAID = 'PAID', 'Paid'
        REFUNDED = 'REFUNDED', 'Refunded'

    payment_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    payment_date = models.DateField(auto_now_add=True)
    amount = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    class Meta:
        db_table = 'payments'
        verbose_name = 'Payment'
        verbose_name_plural = 'Payments'
        ordering = ['-payment_date']

    def __str__(self) -> str:
        return f'Payment #{self.payment_id} | INR {self.amount} | {self.patient}'


# ---------------------------------------------------------------------------
# 8. Complaint
# ---------------------------------------------------------------------------

class Complaint(models.Model):
    """Patient-filed grievance with optional admin reply."""

    complaint_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='complaints',
    )
    complaint_text = models.CharField(max_length=500)
    reply_text = models.CharField(max_length=500, null=True, blank=True)
    complaint_date = models.DateField(auto_now_add=True)

    class Meta:
        db_table = 'complaints'
        verbose_name = 'Complaint'
        verbose_name_plural = 'Complaints'
        ordering = ['-complaint_date']

    def __str__(self) -> str:
        return f'Complaint #{self.complaint_id} | {self.patient}'


# ---------------------------------------------------------------------------
# 9. Review
# ---------------------------------------------------------------------------

class Review(models.Model):
    """1–5 star patient review of a treating doctor."""

    review_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    review_date = models.DateField(auto_now_add=True)
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    review_text = models.CharField(max_length=500)

    class Meta:
        db_table = 'reviews'
        verbose_name = 'Review'
        verbose_name_plural = 'Reviews'
        ordering = ['-review_date']
        indexes = [models.Index(fields=['doctor', 'rating'])]

    def __str__(self) -> str:
        return (
            f'Review #{self.review_id} | {self.patient} -> '
            f'Dr. {self.doctor.doctor_name} | rating={self.rating}'
        )


# ---------------------------------------------------------------------------
# 10. Feedback
# ---------------------------------------------------------------------------

class Feedback(models.Model):
    """General feedback about the platform itself."""

    feedback_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='feedbacks',
    )
    feedback_date = models.DateField(auto_now_add=True)
    feedback_text = models.CharField(max_length=500)

    class Meta:
        db_table = 'feedbacks'
        verbose_name = 'Feedback'
        verbose_name_plural = 'Feedbacks'
        ordering = ['-feedback_date']

    def __str__(self) -> str:
        return f'Feedback #{self.feedback_id} | {self.patient}'


# ---------------------------------------------------------------------------
# Specialization (admin-managed reference table — drives doctor sign-up
# and patient search filters).
# ---------------------------------------------------------------------------

class Specialization(models.Model):
    """Admin-managed list of supported medical specialties."""

    specialization_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=255, blank=True, default='')
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'specializations'
        verbose_name = 'Specialization'
        verbose_name_plural = 'Specializations'
        ordering = ['name']

    def __str__(self) -> str:
        return self.name
