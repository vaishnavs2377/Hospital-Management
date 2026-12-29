from datetime import date, timedelta
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from apps.accounts.mixins import AdminRequiredMixin, DoctorRequiredMixin, get_user_clinic
from apps.directory.models import DoctorProfile
from .forms import HolidayForm, LeaveForm, WorkingHoursForm
from .models import Holiday, Leave, Slot, WorkingHours
from .services import add_leave, build_time_ruler_bars, generate_slots, get_open_slots


class AdminScheduleView(AdminRequiredMixin, View):
    template_name = "scheduling/admin_schedule.html"

    def _context(self, request, selected_doctor=None, leave_form=None, clashes=None):
        clinic = get_user_clinic(request.user)
        doctors = DoctorProfile.objects.filter(is_active=True).select_related("user", "department")
        if clinic:
            doctors = doctors.filter(clinic=clinic)
        doc = selected_doctor or doctors.first()
        hours = WorkingHours.objects.filter(doctor=doc) if doc else []
        leaves = Leave.objects.filter(doctor__in=doctors).select_related("doctor__user").all()[:10]
        holidays = Holiday.objects.filter(Q(clinic__isnull=True) | Q(clinic=clinic)) if clinic else Holiday.objects.all()
        return {
            "doctors": doctors,
            "selected_doctor": doc,
            "hours": hours,
            "leaves": leaves,
            "holidays": holidays,
            "hours_form": WorkingHoursForm(initial={"doctor": doc}),
            "leave_form": leave_form or LeaveForm(initial={"doctor": doc}),
            "holiday_form": HolidayForm(),
            "clashes": clashes or [],
        }

    def get(self, request):
        doc_id = request.GET.get("doctor")
        doc = get_object_or_404(DoctorProfile, pk=doc_id) if doc_id else None
        return render(request, self.template_name, self._context(request, selected_doctor=doc))

    def post(self, request):
        action = request.POST.get("action")
        if action == "save_hours":
            form = WorkingHoursForm(request.POST)
            if form.is_valid():
                d = form.cleaned_data
                WorkingHours.objects.update_or_create(
                    doctor=d["doctor"],
                    weekday=int(d["weekday"]),
                    defaults={"start": d["start"], "end": d["end"]},
                )
                generate_slots(doctor=d["doctor"])
                messages.success(request, f"Saved working hours and updated 30-day slots for {d['doctor'].full_name}.")
                return redirect(f"/admin/schedule/?doctor={d['doctor'].id}")
            messages.error(request, "Invalid working hours.")
            return redirect("scheduling:admin_schedule")

        if action == "add_leave":
            form = LeaveForm(request.POST)
            if form.is_valid():
                d = form.cleaned_data
                leave, clashes = add_leave(
                    doctor=d["doctor"],
                    from_date=d["from_date"],
                    to_date=d["to_date"],
                    full_day=d["full_day"],
                    start_time=d["start_time"],
                    end_time=d["end_time"],
                    reason=d["reason"],
                    actor=request.user,
                    block_now=True,
                )
                if clashes:
                    messages.warning(request, f"Leave added, with {len(clashes)} affected booking(s) to review.")
                else:
                    messages.success(request, "Leave added and unbooked slots blocked.")
                return render(
                    request,
                    self.template_name,
                    self._context(request, selected_doctor=d["doctor"], leave_form=form, clashes=clashes),
                )
            return render(request, self.template_name, self._context(request, leave_form=form), status=400)

        if action == "add_holiday":
            form = HolidayForm(request.POST)
            if form.is_valid():
                h = form.save(commit=False)
                h.clinic = get_user_clinic(request.user)
                h.save()
                messages.success(request, f"Added holiday: {h.name} ({h.date}).")
            else:
                messages.error(request, "Could not add holiday (date may already exist).")
            return redirect("scheduling:admin_schedule")

        return redirect("scheduling:admin_schedule")


class GenerateSlotsView(AdminRequiredMixin, View):
    def post(self, request):
        count = generate_slots()
        messages.success(request, f"Generated {count} new slot(s) for the next 30 days.")
        return redirect(request.META.get("HTTP_REFERER", "/admin/schedule/"))


class DoctorSlotsAPI(View):
    def get(self, request, doctor_id):
        doctor = get_object_or_404(DoctorProfile, pk=doctor_id, is_active=True)
        date_str = request.GET.get("date")
        try:
            target_date = date.fromisoformat(date_str) if date_str else timezone.localdate()
        except ValueError:
            return JsonResponse({"error": "Invalid date format"}, status=400)

        include_within = request.user.is_authenticated and request.user.role == "admin"
        open_ids = set(
            get_open_slots(doctor, target_date, include_within_hour=include_within).values_list("id", flat=True)
        )
        all_slots = Slot.objects.filter(doctor=doctor, date=target_date).order_by("start_time")
        now = timezone.localtime(timezone.now())
        slots_payload = []
        for s in all_slots:
            if s.id in open_ids:
                state = "open"
            elif s.status in (Slot.Status.LEAVE, Slot.Status.BLOCKED):
                state = s.status
            elif s.status == Slot.Status.HELD and s.held_until and s.held_until < now:
                state = "booked"  # inside 1h cutoff if not in open_ids
            else:
                state = "booked"
            slots_payload.append(
                {
                    "id": s.id,
                    "start_time": s.start_time.strftime("%H:%M"),
                    "label": s.start_time.strftime("%I:%M %p").lstrip("0"),
                    "state": state,
                }
            )
        return JsonResponse(
            {
                "date": target_date.isoformat(),
                "date_label": target_date.strftime("%A %d %B %Y"),
                "open_count": len(open_ids),
                "slots": slots_payload,
                "ruler_bars": build_time_ruler_bars(doctor, target_date),
            }
        )


class DoctorAvailabilityAPI(View):
    def get(self, request, doctor_id):
        doctor = get_object_or_404(DoctorProfile, pk=doctor_id, is_active=True)
        today = timezone.localdate()
        days = []
        for offset in range(14):
            d = today + timedelta(days=offset)
            cnt = get_open_slots(doctor, d).count()
            days.append({"date": d.isoformat(), "label": d.strftime("%a %d"), "open_count": cnt})
        return JsonResponse({"doctor_id": doctor.id, "days": days})


class DoctorScheduleView(DoctorRequiredMixin, View):
    template_name = "scheduling/doctor_schedule.html"

    def _context(self, request, leave_form=None, clashes=None):
        doctor = request.user.doctor_profile
        today = timezone.localdate()
        week_start = today - timedelta(days=today.weekday())
        week_days = [week_start + timedelta(days=i) for i in range(7)]
        hours = WorkingHours.objects.filter(doctor=doctor).order_by("weekday")
        leaves = Leave.objects.filter(doctor=doctor, to_date__gte=today).order_by("from_date")
        holidays = Holiday.objects.filter(date__gte=today).order_by("date")
        slots = Slot.objects.filter(
            doctor=doctor, date__gte=week_days[0], date__lte=week_days[-1]
        ).prefetch_related("appointments__patient").order_by("date", "start_time")
        return {
            "doctor": doctor,
            "week_days": week_days,
            "hours": hours,
            "leaves": leaves,
            "holidays": holidays,
            "slots": slots,
            "leave_form": leave_form or LeaveForm(initial={"doctor": doctor}),
            "clashes": clashes or [],
        }

    def get(self, request):
        return render(request, self.template_name, self._context(request))

    def post(self, request):
        doctor = request.user.doctor_profile
        post_data = request.POST.copy()
        post_data["doctor"] = str(doctor.pk)
        form = LeaveForm(post_data)
        if form.is_valid():
            d = form.cleaned_data
            leave, clashes = add_leave(
                doctor=doctor,
                from_date=d["from_date"],
                to_date=d["to_date"],
                full_day=d["full_day"],
                start_time=d["start_time"],
                end_time=d["end_time"],
                reason=d["reason"],
                actor=request.user,
                block_now=True,
            )
            if clashes:
                messages.warning(request, f"Leave marked, with {len(clashes)} affected appointment(s) to review.")
            else:
                messages.success(request, "Leave marked and unbooked slots blocked.")
            return render(request, self.template_name, self._context(request, leave_form=form, clashes=clashes))
        return render(request, self.template_name, self._context(request, leave_form=form), status=400)
