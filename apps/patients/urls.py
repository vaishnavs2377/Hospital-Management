from django.urls import path
from .views import AdminPatientsView, PatientDashboardView, PatientLookupAPI, PatientProfileView

app_name = "patients"

urlpatterns = [
    path("dashboard/", PatientDashboardView.as_view(), name="dashboard"),
    path("profile/", PatientProfileView.as_view(), name="profile"),
    path("admin/patients/", AdminPatientsView.as_view(), name="admin_patients"),
    path("api/patients/lookup/", PatientLookupAPI.as_view(), name="patient_lookup_api"),
]
