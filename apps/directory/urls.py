from django.urls import path
from .views import (
    AdminDepartmentsView,
    AdminDoctorsView,
    DoctorDetailView,
    DoctorListView,
    DoctorProfileReadonlyView,
)

app_name = "directory"

urlpatterns = [
    path("doctors/", DoctorListView.as_view(), name="doctor_list"),
    path("doctors/<slug:slug>/", DoctorDetailView.as_view(), name="doctor_detail"),
    path("doctor/profile/", DoctorProfileReadonlyView.as_view(), name="doctor_profile"),
    path("admin/doctors/", AdminDoctorsView.as_view(), name="admin_doctors"),
    path("admin/departments/", AdminDepartmentsView.as_view(), name="admin_departments"),
]
