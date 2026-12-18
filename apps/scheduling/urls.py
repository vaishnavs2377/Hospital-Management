from django.urls import path
from .views import (
    AdminScheduleView,
    DoctorAvailabilityAPI,
    DoctorScheduleView,
    DoctorSlotsAPI,
    GenerateSlotsView,
)

app_name = "scheduling"

urlpatterns = [
    path("doctor/schedule/", DoctorScheduleView.as_view(), name="doctor_schedule"),
    path("admin/schedule/", AdminScheduleView.as_view(), name="admin_schedule"),
    path("admin/schedule/generate/", GenerateSlotsView.as_view(), name="generate_slots"),
    path("api/doctors/<int:doctor_id>/slots/", DoctorSlotsAPI.as_view(), name="doctor_slots_api"),
    path("api/doctors/<int:doctor_id>/availability/", DoctorAvailabilityAPI.as_view(), name="doctor_availability_api"),
]
