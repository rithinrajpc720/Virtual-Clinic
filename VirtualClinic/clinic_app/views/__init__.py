"""
Virtual Clinic — Views package.
================================
Re-exports every view from the per-role modules so ``urls.py`` can keep
its import statements small.
"""
from .admin_views import (
    AdminDashboardView,
    AdminRequiredMixin,
    ComplaintReplyView,
    DoctorVerificationView,
    SpecializationManagementView,
)
from .auth_views import (
    LoginView,
    LogoutGetView,
    LogoutView,
    RegisterDoctorView,
    RegisterPatientView,
)
from .doctor_views import (
    AppointmentStatusView,
    DoctorDashboardView,
    DoctorRequiredMixin,
    EHRManagementView,
    ScheduleManagementView,
)
from .patient_views import (
    BookAppointmentView,
    CancelAppointmentView,
    ComplaintView,
    EHRVaultView,
    FeedbackView,
    PatientDashboardView,
    PatientRequiredMixin,
    PaymentView,
    ReviewView,
)

__all__ = [
    # auth
    'LoginView', 'LogoutView', 'LogoutGetView',
    'RegisterDoctorView', 'RegisterPatientView',
    # admin
    'AdminDashboardView', 'AdminRequiredMixin', 'ComplaintReplyView',
    'DoctorVerificationView', 'SpecializationManagementView',
    # doctor
    'AppointmentStatusView', 'DoctorDashboardView', 'DoctorRequiredMixin',
    'EHRManagementView', 'ScheduleManagementView',
    # patient
    'BookAppointmentView', 'CancelAppointmentView', 'ComplaintView',
    'EHRVaultView', 'FeedbackView', 'PatientDashboardView',
    'PatientRequiredMixin', 'PaymentView', 'ReviewView',
]
