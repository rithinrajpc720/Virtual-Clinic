"""
Virtual Clinic - Modular Application Routing Parameters
========================================================
All URL patterns organized by role module for clean separation.
"""
from django.urls import path
from clinic_app.views.auth_views import (
    LoginView, RegisterPatientView, RegisterDoctorView, LogoutView
)
from clinic_app.views.admin_views import (
    AdminDashboardView, DoctorVerificationView, ComplaintReplyView
)
from clinic_app.views.doctor_views import (
    DoctorDashboardView, ScheduleManagementView,
    AppointmentStatusView, EHRManagementView
)
from clinic_app.views.patient_views import (
    PatientDashboardView, BookAppointmentView, EHRVaultView,
    PaymentView, ReviewView, ComplaintView, FeedbackView,
    CancelAppointmentView
)

urlpatterns = [
    # ===== Authentication Routes =====
    path('auth/login/', LoginView.as_view(), name='login'),
    path('auth/register/patient/', RegisterPatientView.as_view(), name='register_patient'),
    path('auth/register/doctor/', RegisterDoctorView.as_view(), name='register_doctor'),
    path('auth/logout/', LogoutView.as_view(), name='logout'),

    # ===== Admin Routes =====
    path('admin/dashboard/', AdminDashboardView.as_view(), name='admin_dashboard'),
    path('admin/verify-doctor/<int:doctor_id>/', DoctorVerificationView.as_view(), name='verify_doctor'),
    path('admin/reply-complaint/<int:complaint_id>/', ComplaintReplyView.as_view(), name='reply_complaint'),

    # ===== Doctor Routes =====
    path('doctor/dashboard/', DoctorDashboardView.as_view(), name='doctor_dashboard'),
    path('doctor/schedule/', ScheduleManagementView.as_view(), name='manage_schedule'),
    path('doctor/appointment/<int:appointment_id>/status/', AppointmentStatusView.as_view(), name='update_appointment_status'),
    path('doctor/ehr/', EHRManagementView.as_view(), name='ehr_management'),

    # ===== Patient Routes =====
    path('patient/dashboard/', PatientDashboardView.as_view(), name='patient_dashboard'),
    path('patient/book/', BookAppointmentView.as_view(), name='book_appointment'),
    path('patient/ehr-vault/', EHRVaultView.as_view(), name='ehr_vault'),
    path('patient/payment/', PaymentView.as_view(), name='make_payment'),
    path('patient/review/', ReviewView.as_view(), name='submit_review'),
    path('patient/complaint/', ComplaintView.as_view(), name='submit_complaint'),
    path('patient/feedback/', FeedbackView.as_view(), name='submit_feedback'),
    path('patient/cancel-appointment/<int:appointment_id>/', CancelAppointmentView.as_view(), name='cancel_appointment'),
]
