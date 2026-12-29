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
    DOCTOR_COORDS = {
        "chittur road": (10.7685, 76.6578),
        "civil station": (10.7658, 76.6535),
        "robinson road": (10.7742, 76.6502),
        "stadium bypass": (10.7750, 76.6510),
    }

    def get(self, request):
        base_template = "base_patient.html" if (request.user.is_authenticated and request.user.role == "patient") else "base_public.html"
        doc_slug = request.GET.get("doctor")
        target_doctor = DoctorProfile.objects.filter(slug=doc_slug).select_related("user", "department", "clinic").first() if doc_slug else None
        lat, lng = 10.7750, 76.6510
        pin_title = "Halcyon Clinic"
        pin_addr = "Stadium Bypass Road, Palayapettai, Palakkad"
        if target_doctor:
            pin_title = target_doctor.full_name
            if target_doctor.clinic:
                pin_title = f"{target_doctor.full_name} — {target_doctor.clinic.name}"
                pin_addr = target_doctor.clinic.address
                lat, lng = target_doctor.clinic.latitude, target_doctor.clinic.longitude
            else:
                pin_addr = target_doctor.room
                room_low = target_doctor.room.lower()
                for key, coords in self.DOCTOR_COORDS.items():
                    if key in room_low:
                        lat, lng = coords
                        break
        return render(
            request,
            "core/find_us.html",
            {
                "base_template": base_template,
                "target_lat": lat,
                "target_lng": lng,
                "pin_title": pin_title,
                "pin_addr": pin_addr,
            },
        )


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
