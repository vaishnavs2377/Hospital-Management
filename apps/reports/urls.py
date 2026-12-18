from django.urls import path
from .views import AdminDashboardView, AdminReportsView

app_name = "reports"

urlpatterns = [
    path("admin/", AdminDashboardView.as_view(), name="admin_dashboard"),
    path("admin/reports/", AdminReportsView.as_view(), name="admin_reports"),
]
