"""
Admin Views - Master Control Operations & Verification Pipelines
=================================================================
Handles admin dashboard analytics, doctor verification workflows,
complaint management, and system feedback monitoring.
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.views import View
from django.http import HttpResponseForbidden
from django.db.models import Count, Avg

from clinic_app.models import (
    User, Patient, Doctor, Appointment,
    Complaint, Feedback, Review, Payment
)


class AdminRequiredMixin(LoginRequiredMixin):
    """
    Custom mixin enforcing ADMIN role access.
    Redirects unauthorized access attempts with notification.
    """
    login_url = '/auth/login/'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please log in to access the admin panel.')
            return redirect(self.login_url)
        if request.user.role != 'ADMIN':
            messages.error(request, 'Access denied. Admin privileges required.')
            return redirect('login')
        return super().dispatch(request, *args, **kwargs)


class AdminDashboardView(AdminRequiredMixin, View):
    """
    Analytical Metric Dashboard with real-time statistics.
    Displays totals for doctors, patients, appointments, and system health.
    """
    template_name = 'admin/dashboard.html'

    def get(self, request):
        # Aggregate analytics
        total_doctors = Doctor.objects.count()
        approved_doctors = Doctor.objects.filter(approval_status='APPROVED').count()
        pending_doctors = Doctor.objects.filter(approval_status='PENDING').count()
        total_patients = Patient.objects.count()
        total_appointments = Appointment.objects.count()
        pending_appointments = Appointment.objects.filter(status='PENDING').count()
        completed_appointments = Appointment.objects.filter(status='COMPLETED').count()
        total_payments = Payment.objects.count()

        # Specialization breakdown
        specializations = (
            Doctor.objects.filter(approval_status='APPROVED')
            .values('specialization')
            .annotate(count=Count('doctor_id'))
            .order_by('-count')
        )

        # Pending doctor verifications
        pending_verifications = Doctor.objects.filter(
            approval_status='PENDING'
        ).select_related('user')

        # Recent complaints
        open_complaints = Complaint.objects.filter(
            reply_text__isnull=True
        ).select_related('patient__user').order_by('-complaint_date')[:10]

        # Recent feedback
        recent_feedback = Feedback.objects.select_related(
            'patient__user'
        ).order_by('-feedback_date')[:10]

        context = {
            'total_doctors': total_doctors,
            'approved_doctors': approved_doctors,
            'pending_doctors': pending_doctors,
            'total_patients': total_patients,
            'total_appointments': total_appointments,
            'pending_appointments': pending_appointments,
            'completed_appointments': completed_appointments,
            'total_payments': total_payments,
            'specializations': specializations,
            'pending_verifications': pending_verifications,
            'open_complaints': open_complaints,
            'recent_feedback': recent_feedback,
        }
        return render(request, self.template_name, context)


class DoctorVerificationView(AdminRequiredMixin, View):
    """
    Doctor approval/rejection verification pipeline.
    Handles approval status transitions for registered doctors.
    """

    def post(self, request, doctor_id):
        action = request.POST.get('action', '').strip()
        doctor = get_object_or_404(Doctor, doctor_id=doctor_id)

        if action == 'approve':
            doctor.approval_status = 'APPROVED'
            doctor.save()
            messages.success(
                request,
                f'Dr. {doctor.doctor_name} has been approved successfully.'
            )
        elif action == 'reject':
            doctor.approval_status = 'REJECTED'
            doctor.save()
            messages.warning(
                request,
                f'Dr. {doctor.doctor_name} registration has been rejected.'
            )
        else:
            messages.error(request, 'Invalid verification action.')

        return redirect('admin_dashboard')


class ComplaintReplyView(AdminRequiredMixin, View):
    """
    Help desk ticket reply handler.
    Allows admin to respond to patient complaints.
    """

    def post(self, request, complaint_id):
        complaint = get_object_or_404(Complaint, complaint_id=complaint_id)
        reply_text = request.POST.get('reply_text', '').strip()

        if not reply_text:
            messages.error(request, 'Reply text cannot be empty.')
            return redirect('admin_dashboard')

        complaint.reply_text = reply_text
        complaint.save()
        messages.success(request, 'Reply sent to patient successfully.')
        return redirect('admin_dashboard')
