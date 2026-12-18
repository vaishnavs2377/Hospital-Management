from django.urls import path
from .views import AdminAuditView

app_name = "audit"

urlpatterns = [
    path("admin/audit/", AdminAuditView.as_view(), name="admin_audit"),
]
