from django.urls import path
from .views import (
    AccessDeniedView,
    AdminDashboardPlaceholderView,
    DoctorTodayPlaceholderView,
    FindUsView,
    HomeView,
    PatientDashboardPlaceholderView,
    StyleGuideView,
)

app_name = "core"

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("find-us/", FindUsView.as_view(), name="find_us"),
    path("style-guide/", StyleGuideView.as_view(), name="style_guide"),
    path("access-denied/", AccessDeniedView.as_view(), name="access_denied"),
]
