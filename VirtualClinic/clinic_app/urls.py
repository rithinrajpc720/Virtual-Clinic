"""
Virtual Clinic — URL dispatch table.
======================================

Explicit, descriptive URL patterns grouped by role module:
* ``/auth/...``     — login, logout, registration
* ``/admin/...``    — admin command desk surface
* ``/doctor/...``   — doctor workbench
* ``/patient/...``  — patient hub

The URL names mirror the conceptual operation (``verify_doctor``,
``book_appointment``, ``ehr_vault``, etc.) so templates can use the
``{% url %}`` tag without hard-coding paths.
"""
from django.urls import path

from clinic_app.views import (
    # auth
    LoginView, LogoutView, LogoutGetView,
    RegisterDoctorView, RegisterPatientView,
    # admin
    AdminDashboardView, ComplaintReplyView,
    DoctorVerificationView, SpecializationManagementView,
    # doctor
    AppointmentStatusView, DoctorDashboardView,
    EHRManagementView, ScheduleManagementView,
    # patient
    BookAppointmentView, CancelAppointmentView, ComplaintView,
    EHRVaultView, FeedbackView, PatientDashboardView,
    PaymentView, ReviewView,
)


urlpatterns = [
    # ===== Authentication =====
    path('auth/login/',
         LoginView.as_view(),
         name='login'),
    path('auth/register/patient/',
         RegisterPatientView.as_view(),
         name='register_patient'),
    path('auth/register/doctor/',
         RegisterDoctorView.as_view(),
         name='register_doctor'),
    path('auth/logout/',
         LogoutView.as_view(),
         name='logout_post'),
    path('auth/sign-out/',
         LogoutGetView.as_view(),
         name='logout'),

    # ===== Admin command desk =====
    path('admin-dashboard/',
         AdminDashboardView.as_view(),
         name='admin_dashboard'),
    path('admin/approve-doctor/<int:doctor_id>/',
         DoctorVerificationView.as_view(),
         name='verify_doctor'),
    path('admin/manage-specializations/',
         SpecializationManagementView.as_view(),
         name='manage_specializations'),
    path('admin/complaints/reply/<int:complaint_id>/',
         ComplaintReplyView.as_view(),
         name='reply_complaint'),

    # ===== Doctor workbench =====
    path('doctor/dashboard/',
         DoctorDashboardView.as_view(),
         name='doctor_dashboard'),
    path('doctor/schedule/manage/',
         ScheduleManagementView.as_view(),
         name='manage_schedule'),
    path('doctor/appointment/update/<int:appointment_id>/',
         AppointmentStatusView.as_view(),
         name='update_appointment_status'),
    path('doctor/ehr/manage/',
         EHRManagementView.as_view(),
         name='ehr_management'),

    # ===== Patient hub =====
    path('patient/dashboard/',
         PatientDashboardView.as_view(),
         name='patient_dashboard'),
    path('patient/doctors/search/',
         BookAppointmentView.as_view(),
         name='book_appointment'),
    path('patient/appointment/book/',
         BookAppointmentView.as_view(),
         name='confirm_booking'),
    path('patient/appointment/cancel/<int:appointment_id>/',
         CancelAppointmentView.as_view(),
         name='cancel_appointment'),
    path('patient/payment/process/',
         PaymentView.as_view(),
         name='make_payment'),
    path('patient/ehr/vault/',
         EHRVaultView.as_view(),
         name='ehr_vault'),
    path('patient/review/submit/',
         ReviewView.as_view(),
         name='submit_review'),
    path('patient/complaint/submit/',
         ComplaintView.as_view(),
         name='submit_complaint'),
    path('patient/feedback/submit/',
         FeedbackView.as_view(),
         name='submit_feedback'),
]
