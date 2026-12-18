from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from apps.accounts.mixins import AdminRequiredMixin, DoctorRequiredMixin, PatientRequiredMixin
from apps.directory.models import Department, DoctorProfile
from apps.scheduling.models import Slot
from apps.scheduling.services import build_time_ruler_bars


class HomeView(View):
    def get(self, request):
        today = timezone.localdate()
        departments = Department.objects.filter(is_active=True, show_for_booking=True).annotate(
            active_docs=Count("doctors", filter=Q(doctors__is_active=True))
        )
        featured_doctors = DoctorProfile.objects.filter(
            is_active=True, department__is_active=True, department__show_for_booking=True
        ).select_related("user", "department")[:3]
        open_today = []
        for doc in featured_doctors:
            next_slot = Slot.objects.bookable().filter(doctor=doc).order_by("date", "start_time").first()
            bars = build_time_ruler_bars(doc, today)
            open_today.append({"doctor": doc, "next_slot": next_slot, "bars": bars})
        return render(
            request,
            "core/home.html",
            {"departments": departments, "open_today": open_today, "today": today},
        )


class FindUsView(View):
    def get(self, request):
        base_template = "base_patient.html" if (request.user.is_authenticated and request.user.role == "patient") else "base_public.html"
        return render(request, "core/find_us.html", {"base_template": base_template})


class StyleGuideView(View):
    def get(self, request):
        sample_bars = [
            {"hour": i % 4 == 0, "state": "open" if i in (0, 1, 4, 5, 8, 9) else ("selected" if i in (6, 7) else "booked")}
            for i in range(16)
        ]
        return render(request, "core/style_guide.html", {"sample_bars": sample_bars})


class AccessDeniedView(View):
    def get(self, request):
        return render(request, "core/403.html", {"required_role_label": "authorized users"}, status=403)


def custom_404(request, exception=None):
    return render(request, "core/404.html", status=404)


class PatientDashboardPlaceholderView(PatientRequiredMixin, View):
    def get(self, request):
        return render(request, "core/role_placeholder.html", {"title": "Patient dashboard", "base_template": "base_patient.html"})


class DoctorTodayPlaceholderView(DoctorRequiredMixin, View):
    def get(self, request):
        return render(request, "core/role_placeholder.html", {"title": "Doctor: today", "base_template": "base_staff.html"})


class AdminDashboardPlaceholderView(AdminRequiredMixin, View):
    def get(self, request):
        return render(request, "core/role_placeholder.html", {"title": "Admin: dashboard", "base_template": "base_staff.html"})
