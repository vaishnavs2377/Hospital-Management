from django.contrib import admin
from django.urls import include, path

handler404 = "apps.core.views.custom_404"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("apps.accounts.urls")),
    path("", include("apps.patients.urls")),
    path("", include("apps.directory.urls")),
    path("", include("apps.scheduling.urls")),
    path("", include("apps.appointments.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.reports.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.core.urls")),
]
