import csv
from datetime import date, timedelta
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from apps.accounts.mixins import AdminRequiredMixin, get_user_clinic
from apps.appointments.models import Appointment
from apps.directory.models import Department, DoctorProfile
from apps.scheduling.models import Slot
from .services import build_report, get_needs_attention


class AdminDashboardView(AdminRequiredMixin, View):
    def get(self, request):
        today = timezone.localdate()
        clinic = get_user_clinic(request.user)
        today_appts = Appointment.objects.filter(slot__date=today)
        doctors_qs = DoctorProfile.objects.filter(is_active=True).select_related("user")
        if clinic:
            today_appts = today_appts.filter(doctor__clinic=clinic)
            doctors_qs = doctors_qs.filter(clinic=clinic)

        daily_series = []
        max_cnt = 1
        for off in range(13, -1, -1):
            d = today - timedelta(days=off)
            cnt_qs = Appointment.objects.filter(slot__date=d).exclude(status=Appointment.Status.CANCELLED)
            if clinic:
                cnt_qs = cnt_qs.filter(doctor__clinic=clinic)
            cnt = cnt_qs.count()
            max_cnt = max(max_cnt, cnt)
            daily_series.append({"date": d, "label": d.strftime("%a")[0], "count": cnt})
        for item in daily_series:
            item["height"] = max(8, int((item["count"] / max_cnt) * 100))

        today_by_doctor = []
        for doc in doctors_qs:
            total_s = Slot.objects.filter(doctor=doc, date=today).exclude(status__in=[Slot.Status.BLOCKED, Slot.Status.LEAVE]).count()
            booked_s = Slot.objects.filter(doctor=doc, date=today, status=Slot.Status.BOOKED).count()
            today_by_doctor.append({"doctor": doc, "booked": booked_s, "total": total_s})

        return render(
            request,
            "reports/admin_dashboard.html",
            {
                "today": today,
                "today_total": today_appts.count(),
                "today_confirmed": today_appts.filter(status=Appointment.Status.CONFIRMED).count(),
                "today_completed": today_appts.filter(status=Appointment.Status.COMPLETED).count(),
                "today_cancelled": today_appts.filter(status=Appointment.Status.CANCELLED).count(),
                "today_noshow": today_appts.filter(status=Appointment.Status.NO_SHOW).count(),
                "daily_series": daily_series,
                "today_by_doctor": today_by_doctor,
                "alerts": get_needs_attention(),
            },
        )


class AdminReportsView(AdminRequiredMixin, View):
    def get(self, request):
        today = timezone.localdate()
        default_from = today - timedelta(days=29)
        try:
            date_from = date.fromisoformat(request.GET.get("from", "")) if request.GET.get("from") else default_from
        except ValueError:
            date_from = default_from
        try:
            date_to = date.fromisoformat(request.GET.get("to", "")) if request.GET.get("to") else today
        except ValueError:
            date_to = today

        doc_id = request.GET.get("doctor")
        dept_id = request.GET.get("department")
        doctor = DoctorProfile.objects.filter(pk=doc_id).first() if doc_id else None
        department = Department.objects.filter(pk=dept_id).first() if dept_id else None

        report = build_report(date_from, date_to, doctor=doctor, department=department)

        if request.GET.get("export") == "csv":
            resp = HttpResponse(content_type="text/csv")
            resp["Content-Disposition"] = 'attachment; filename="halcyon_report.csv"'
            writer = csv.writer(resp)
            writer.writerow(["Doctor", "Booked", "Completed", "Cancelled", "No-show", "Coming up", "Slot use %"])
            for row in report["workload"]:
                writer.writerow([
                    row["doctor"].full_name,
                    row["booked"],
                    row["completed"],
                    row["cancelled"],
                    row["no_show"],
                    row["coming_up"],
                    f"{row['slot_use']}%",
                ])
            return resp

        return render(
            request,
            "reports/admin_reports.html",
            {
                "report": report,
                "date_from": date_from,
                "date_to": date_to,
                "doctors": DoctorProfile.objects.all(),
                "departments": Department.objects.all(),
                "selected_doc": doc_id or "",
                "selected_dept": dept_id or "",
            },
        )
