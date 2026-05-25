"""Global URL Configuration for Virtual Clinic."""
from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect


def root_redirect(request):
    """Redirect root to appropriate dashboard based on role."""
    if request.user.is_authenticated:
        role = request.user.role
        if role == 'ADMIN':
            return redirect('admin_dashboard')
        elif role == 'DOCTOR':
            return redirect('doctor_dashboard')
        elif role == 'PATIENT':
            return redirect('patient_dashboard')
    return redirect('login')


urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('', root_redirect, name='home'),
    path('', include('clinic_app.urls')),
]
