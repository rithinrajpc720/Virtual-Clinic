"""
Virtual Clinic - Complete Relational Database Schema Mapping
============================================================
Implements all models with explicit constraints, field validations,
choices, and related_name parameters for strict relational integrity.
"""
from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator, MaxValueValidator


class User(AbstractUser):
    """
    Custom User model extending AbstractUser with role-based access control.
    Supports ADMIN, DOCTOR, and PATIENT roles for multi-tenant authentication.
    """
    ROLE_CHOICES = [
        ('ADMIN', 'Admin'),
        ('DOCTOR', 'Doctor'),
        ('PATIENT', 'Patient'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)

    class Meta:
        db_table = 'users'
        verbose_name = 'User'
        verbose_name_plural = 'Users'

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == 'ADMIN'

    @property
    def is_doctor(self):
        return self.role == 'DOCTOR'

    @property
    def is_patient(self):
        return self.role == 'PATIENT'


class Patient(models.Model):
    """
    Patient profile model linked to User via OneToOne relationship.
    Stores demographic and contact information.
    """
    patient_id = models.AutoField(primary_key=True)
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='patient_profile'
    )
    user_email = models.EmailField(max_length=50)
    house_name = models.CharField(max_length=50)
    place = models.CharField(max_length=50)
    pin = models.IntegerField()
    post = models.CharField(max_length=50)
    user_phone = models.BigIntegerField()

    class Meta:
        db_table = 'patients'
        verbose_name = 'Patient'
        verbose_name_plural = 'Patients'

    def __str__(self):
        return f"Patient: {self.user.get_full_name() or self.user.username}"


class Doctor(models.Model):
    """
    Doctor profile model linked to User via OneToOne relationship.
    Includes specialization, consultation fee, and admin approval status.
    """
    APPROVAL_CHOICES = [
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    ]

    doctor_id = models.AutoField(primary_key=True)
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='doctor_profile'
    )
    doctor_name = models.CharField(max_length=50)
    specialization = models.CharField(max_length=50)
    consultation_fee = models.IntegerField()
    approval_status = models.CharField(
        max_length=10,
        choices=APPROVAL_CHOICES,
        default='PENDING'
    )

    class Meta:
        db_table = 'doctors'
        verbose_name = 'Doctor'
        verbose_name_plural = 'Doctors'

    def __str__(self):
        return f"Dr. {self.doctor_name} ({self.specialization})"

    @property
    def is_approved(self):
        return self.approval_status == 'APPROVED'


class Schedule(models.Model):
    """
    Doctor availability schedule model.
    Tracks specific date and time slots when doctors are available.
    """
    schedule_id = models.AutoField(primary_key=True)
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='schedules'
    )
    available_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        db_table = 'schedules'
        verbose_name = 'Schedule'
        verbose_name_plural = 'Schedules'
        ordering = ['available_date', 'start_time']

    def __str__(self):
        return (
            f"Dr. {self.doctor.doctor_name} | "
            f"{self.available_date} | "
            f"{self.start_time.strftime('%H:%M')}-{self.end_time.strftime('%H:%M')}"
        )


class Appointment(models.Model):
    """
    Appointment model linking patients, doctors, and schedules.
    Tracks appointment lifecycle through status transitions.
    """
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('CONFIRMED', 'Confirmed'),
        ('COMPLETED', 'Completed'),
        ('CANCELLED', 'Cancelled'),
    ]

    appointment_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='appointments'
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='appointments'
    )
    schedule = models.ForeignKey(
        Schedule,
        on_delete=models.CASCADE,
        related_name='linked_appointments'
    )
    appointment_date = models.DateTimeField()
    status = models.CharField(
        max_length=15,
        choices=STATUS_CHOICES,
        default='PENDING'
    )

    class Meta:
        db_table = 'appointments'
        verbose_name = 'Appointment'
        verbose_name_plural = 'Appointments'
        ordering = ['-appointment_date']

    def __str__(self):
        return (
            f"Appt #{self.appointment_id} | "
            f"{self.patient} → Dr. {self.doctor.doctor_name} | "
            f"{self.get_status_display()}"
        )


class E_Health_Record(models.Model):
    """
    Electronic Health Record (EHR) model.
    Stores clinical diagnosis and prescriptions linked to specific appointments.
    """
    ehr_id = models.AutoField(primary_key=True)
    appointment = models.OneToOneField(
        Appointment,
        on_delete=models.CASCADE,
        related_name='ehr_record'
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='ehr_records'
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='ehr_records'
    )
    diagnosis = models.TextField()
    prescription = models.TextField()

    class Meta:
        db_table = 'e_health_records'
        verbose_name = 'E-Health Record'
        verbose_name_plural = 'E-Health Records'

    def __str__(self):
        return f"EHR #{self.ehr_id} | Patient: {self.patient} | Dr. {self.doctor.doctor_name}"


class Payment(models.Model):
    """
    Payment model tracking consultation fee transactions.
    Links payments to specific appointments and patients.
    """
    payment_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    payment_date = models.DateField(auto_now_add=True)
    amount = models.CharField(max_length=10)

    class Meta:
        db_table = 'payments'
        verbose_name = 'Payment'
        verbose_name_plural = 'Payments'
        ordering = ['-payment_date']

    def __str__(self):
        return f"Payment #{self.payment_id} | ₹{self.amount} | {self.patient}"


class Complaint(models.Model):
    """
    Patient complaint model for issue tracking and resolution.
    Supports admin reply workflow for complaint resolution.
    """
    complaint_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='complaints'
    )
    complaint_text = models.CharField(max_length=255)
    reply_text = models.CharField(max_length=255, null=True, blank=True)
    complaint_date = models.DateField(auto_now_add=True)

    class Meta:
        db_table = 'complaints'
        verbose_name = 'Complaint'
        verbose_name_plural = 'Complaints'
        ordering = ['-complaint_date']

    def __str__(self):
        return f"Complaint #{self.complaint_id} | {self.patient}"


class Review(models.Model):
    """
    Doctor review model allowing patients to rate and review doctors.
    Enforces rating validation between 1 and 5.
    """
    review_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    review_date = models.DateField(auto_now_add=True)
    rating = models.IntegerField(
        validators=[
            MinValueValidator(1),
            MaxValueValidator(5)
        ]
    )
    review_text = models.CharField(max_length=255)

    class Meta:
        db_table = 'reviews'
        verbose_name = 'Review'
        verbose_name_plural = 'Reviews'
        ordering = ['-review_date']

    def __str__(self):
        return f"Review #{self.review_id} | {self.patient} → Dr. {self.doctor.doctor_name} | ★{self.rating}"


class Feedback(models.Model):
    """
    Application feedback model for general system insights from patients.
    """
    feedback_id = models.AutoField(primary_key=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name='feedbacks'
    )
    feedback_date = models.DateField(auto_now_add=True)
    feedback_text = models.CharField(max_length=255)

    class Meta:
        db_table = 'feedbacks'
        verbose_name = 'Feedback'
        verbose_name_plural = 'Feedbacks'
        ordering = ['-feedback_date']

    def __str__(self):
        return f"Feedback #{self.feedback_id} | {self.patient}"
