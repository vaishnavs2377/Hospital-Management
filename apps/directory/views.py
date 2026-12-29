from datetime import date, timedelta
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from apps.accounts.mixins import AdminRequiredMixin, DoctorRequiredMixin, get_user_clinic
from apps.accounts.models import User
from apps.scheduling.models import Slot, WorkingHours
from apps.scheduling.services import build_time_ruler_bars, get_open_slots
from .forms import DepartmentForm, DoctorCreateForm
from .models import Clinic, Department, DoctorProfile
from .services import activate_doctor, deactivate_department, deactivate_doctor


class AdminDoctorsView(AdminRequiredMixin, View):
    template_name = "directory/admin_doctors.html"

    def get(self, request):
        clinic = get_user_clinic(request.user)
        doctors = DoctorProfile.objects.select_related("user", "department", "clinic").all()
        if clinic:
            doctors = doctors.filter(clinic=clinic)
        q = (request.GET.get("q") or "").strip()
        dept_id = request.GET.get("department")
        status_filter = request.GET.get("status", "all")

        if q:
            doctors = doctors.filter(Q(user__full_name__icontains=q) | Q(speciality__icontains=q))
        if dept_id:
            doctors = doctors.filter(department_id=dept_id)
        if status_filter == "active":
            doctors = doctors.filter(is_active=True)
        elif status_filter == "inactive":
            doctors = doctors.filter(is_active=False)

        return render(
            request,
            self.template_name,
            {
                "doctors": doctors,
                "departments": Department.objects.all(),
                "form": DoctorCreateForm(),
                "q": q,
                "selected_dept": dept_id,
                "status_filter": status_filter,
            },
        )

    @transaction.atomic
    def post(self, request):
        action = request.POST.get("action")
        if action == "toggle_active":
            clinic = get_user_clinic(request.user)
            qs = DoctorProfile.objects.all()
            if clinic:
                qs = qs.filter(clinic=clinic)
            doc = get_object_or_404(qs, pk=request.POST.get("doctor_id"))
            if doc.is_active:
                deactivate_doctor(doc, request.user)
                messages.info(request, f"{doc.full_name} deactivated. Past history remains intact.")
            else:
                activate_doctor(doc, request.user)
                messages.success(request, f"{doc.full_name} activated.")
            return redirect("directory:admin_doctors")

        form = DoctorCreateForm(request.POST)
        if not form.is_valid():
            doctors = DoctorProfile.objects.select_related("user", "department").all()
            return render(
                request,
                self.template_name,
                {"doctors": doctors, "departments": Department.objects.all(), "form": form},
                status=400,
            )
        d = form.cleaned_data
        user = User.objects.create_user(
            email=d["email"],
            password=d["password"] or "HalcyonDoc123!",
            role=User.Role.DOCTOR,
            full_name=d["full_name"],
            mobile=d["mobile"],
        )
        DoctorProfile.objects.create(
            user=user,
            department=d["department"],
            clinic=get_user_clinic(request.user),
            speciality=d["speciality"],
            qualification=d["qualification"],
            experience_years=d["experience_years"],
            consultation_fee=d["consultation_fee"],
            room=d["room"],
            slot_minutes=int(d["slot_minutes"]),
            bio=d["bio"],
            is_active=d["is_active"],
        )
        messages.success(request, f"Added {d['full_name']}.")
        return redirect("directory:admin_doctors")


class AdminDepartmentsView(AdminRequiredMixin, View):
    template_name = "directory/admin_departments.html"

    def get(self, request):
        departments = Department.objects.annotate(doctor_count=Count("doctors")).all()
        return render(
            request,
            self.template_name,
            {"departments": departments, "form": DepartmentForm()},
        )

    @transaction.atomic
    def post(self, request):
        action = request.POST.get("action")
        if action == "toggle_active":
            dept = get_object_or_404(Department, pk=request.POST.get("department_id"))
            if dept.is_active:
                deactivate_department(dept, request.user)
                messages.info(request, f"{dept.name} hidden from booking. History stays visible.")
            else:
                dept.is_active = True
                dept.show_for_booking = True
                dept.save(update_fields=["is_active", "show_for_booking"])
                messages.success(request, f"{dept.name} activated.")
            return redirect("directory:admin_departments")

        form = DepartmentForm(request.POST)
        if not form.is_valid():
            departments = Department.objects.annotate(doctor_count=Count("doctors")).all()
            return render(
                request,
                self.template_name,
                {"departments": departments, "form": form},
                status=400,
            )
        dept = form.save()
        messages.success(request, f"Saved department {dept.name}.")
        return redirect("directory:admin_departments")


class DoctorListView(View):
    template_name = "directory/doctor_list.html"

    def get(self, request):
        doctors_qs = DoctorProfile.objects.filter(
            is_active=True, department__is_active=True, department__show_for_booking=True
        ).select_related("user", "department", "clinic")

        q = (request.GET.get("q") or "").strip()
        dept_id = request.GET.get("department")
        clinic_id = request.GET.get("clinic")
        avail = request.GET.get("available", "any")
        pick_date = request.GET.get("date")

        if q:
            doctors_qs = doctors_qs.filter(
                Q(user__full_name__icontains=q)
                | Q(speciality__icontains=q)
                | Q(department__name__icontains=q)
                | Q(clinic__name__icontains=q)
                | Q(clinic__city__icontains=q)
            )
        if dept_id:
            doctors_qs = doctors_qs.filter(department_id=dept_id)
        if clinic_id:
            doctors_qs = doctors_qs.filter(clinic_id=clinic_id)

        today = timezone.localdate()
        cards = []
        for doc in doctors_qs:
            next_slot = Slot.objects.bookable().filter(doctor=doc).order_by("date", "start_time").first()
            if avail == "today" and (not next_slot or next_slot.date != today):
                continue
            if avail == "week" and (not next_slot or next_slot.date > today + timedelta(days=7)):
                continue
            if avail == "date" and pick_date:
                try:
                    d_obj = date.fromisoformat(pick_date)
                    if not Slot.objects.bookable().filter(doctor=doc, date=d_obj).exists():
                        continue
                except ValueError:
                    pass

            bars_14 = []
            for off in range(14):
                d = today + timedelta(days=off)
                cnt = get_open_slots(doc, d).count()
                bars_14.append({"date": d, "count": cnt, "height": min(28, max(4, cnt * 3))})

            cards.append({"doctor": doc, "next_slot": next_slot, "bars_14": bars_14})

        cards.sort(key=lambda c: (c["next_slot"].date, c["next_slot"].start_time) if c["next_slot"] else (date.max, timezone.localtime().time()))
        departments = Department.objects.filter(is_active=True, show_for_booking=True).annotate(
            active_docs=Count("doctors", filter=Q(doctors__is_active=True))
        )
        return render(
            request,
            self.template_name,
            {
                "doctor_cards": cards,
                "departments": departments,
                "clinics": Clinic.objects.filter(is_active=True),
                "q": q,
                "selected_dept": dept_id,
                "selected_clinic": clinic_id,
                "avail": avail,
                "pick_date": pick_date or "",
            },
        )


class DoctorDetailView(View):
    template_name = "directory/doctor_detail.html"

    def get(self, request, slug):
        doctor = get_object_or_404(
            DoctorProfile.objects.select_related("user", "department"),
            slug=slug,
            is_active=True,
            department__is_active=True,
            department__show_for_booking=True,
        )
        today = timezone.localdate()
        date_str = request.GET.get("date")
        try:
            selected_date = date.fromisoformat(date_str) if date_str else today
        except ValueError:
            selected_date = today

        if selected_date < today or selected_date > today + timedelta(days=30):
            selected_date = today

        date_strip = []
        for offset in range(14):
            d = today + timedelta(days=offset)
            cnt = get_open_slots(doctor, d).count()
            date_strip.append({"date": d, "iso": d.isoformat(), "open_count": cnt})

        open_ids = set(get_open_slots(doctor, selected_date).values_list("id", flat=True))
        day_slots = Slot.objects.filter(doctor=doctor, date=selected_date).order_by("start_time")
        weekly_hours = WorkingHours.objects.filter(doctor=doctor).order_by("weekday")
        ruler_bars = build_time_ruler_bars(doctor, selected_date)

        return render(
            request,
            self.template_name,
            {
                "doctor": doctor,
                "selected_date": selected_date,
                "selected_date_iso": selected_date.isoformat(),
                "date_strip": date_strip,
                "day_slots": day_slots,
                "open_ids": open_ids,
                "weekly_hours": weekly_hours,
                "ruler_bars": ruler_bars,
            },
        )


class DoctorProfileReadonlyView(DoctorRequiredMixin, View):
    def get(self, request):
        doctor = request.user.doctor_profile
        weekly_hours = WorkingHours.objects.filter(doctor=doctor).order_by("weekday")
        return render(request, "directory/doctor_profile_readonly.html", {"doctor": doctor, "weekly_hours": weekly_hours})
