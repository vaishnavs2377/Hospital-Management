import base64
from datetime import datetime, timedelta
from io import BytesIO
import qrcode
from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from apps.accounts.forms import normalize_mobile
from apps.accounts.mixins import AdminRequiredMixin, DoctorRequiredMixin, PatientRequiredMixin, get_user_clinic
from apps.directory.models import Department, DoctorProfile
from apps.notifications.services import send_booking_confirmation
from apps.patients.models import PatientProfile
from apps.payments.services import create_desk_payment
from apps.scheduling.models import Slot
from apps.scheduling.services import get_open_slots
from .forms import VisitDetailsForm
from .models import Appointment
from .services import (
    BookingError,
    CancelWindowClosedError,
    InvalidStateError,
    OverlapError,
    SlotUnavailableError,
    TooEarlyError,
    can_mark_outcome,
    can_patient_cancel,
    cancel_appointment,
    check_overlap,
    confirm_booking,
    mark_outcome,
    reschedule_appointment,
    update_doctor_notes,
)


def _qr_base64(payload: str) -> str:
    img = qrcode.make(payload)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class VisitDetailsView(PatientRequiredMixin, View):
    template_name = "appointments/visit_details.html"

    def get(self, request):
        slot_id = request.GET.get("slot_id") or (request.session.get("pending_booking") or {}).get("slot_id")
        if not slot_id:
            return redirect("directory:doctor_list")
        slot = get_object_or_404(Slot.objects.select_related("doctor", "doctor__department", "doctor__user"), pk=slot_id)
        patient = request.user.patient_profile

        overlap_error = None
        try:
            check_overlap(patient, slot)
        except OverlapError as exc:
            overlap_error = str(exc)

        form = VisitDetailsForm(
            initial={
                "contact_mobile": patient.mobile,
                "contact_email": patient.email or request.user.email,
            }
        )
        return render(
            request,
            self.template_name,
            {"slot": slot, "patient": patient, "form": form, "overlap_error": overlap_error},
        )

    def post(self, request):
        slot_id = request.POST.get("slot_id")
        slot = get_object_or_404(Slot.objects.select_related("doctor", "doctor__department", "doctor__user"), pk=slot_id)
        patient = request.user.patient_profile
        form = VisitDetailsForm(request.POST)

        overlap_error = None
        try:
            check_overlap(patient, slot)
        except OverlapError as exc:
            overlap_error = str(exc)

        if overlap_error or not form.is_valid():
            return render(
                request,
                self.template_name,
                {"slot": slot, "patient": patient, "form": form, "overlap_error": overlap_error},
                status=400,
            )

        request.session["pending_booking"] = {
            "slot_id": slot.id,
            "visit_type": form.cleaned_data["visit_type"],
            "reason": form.cleaned_data["reason"],
            "contact_mobile": form.cleaned_data["contact_mobile"],
            "contact_email": form.cleaned_data["contact_email"],
        }

        if request.POST.get("payment_choice") == "desk":
            return self._confirm_desk(request, slot, patient)
        return redirect("payments:checkout")

    def _confirm_desk(self, request, slot, patient):
        pending = request.session.get("pending_booking", {})
        try:
            appt = confirm_booking(
                slot_id=slot.id,
                patient=patient,
                details=pending,
                booked_by=request.user,
                booked_via=Appointment.BookedVia.ONLINE,
            )
            create_desk_payment(appt)
            send_booking_confirmation(appt)
            request.session.pop("pending_booking", None)
            return redirect("appointments:confirmation_slip", reference=appt.reference)
        except SlotUnavailableError:
            open_slots = get_open_slots(slot.doctor, slot.date)[:4]
            return render(
                request,
                "appointments/slot_taken.html",
                {"slot": slot, "open_slots": open_slots},
                status=409,
            )
        except OverlapError as exc:
            messages.error(request, str(exc))
            return redirect("directory:doctor_detail", slug=slot.doctor.slug)


class BookingConfirmationView(PatientRequiredMixin, View):
    def get(self, request, reference):
        appt = get_object_or_404(
            Appointment.objects.select_related("patient", "doctor__user", "doctor__department", "slot"),
            reference=reference,
            patient=request.user.patient_profile,
        )
        payment = appt.payments.order_by("-created_at").first()
        qr_data = _qr_base64(f"HALCYON|{appt.reference}|{appt.patient.patient_code}|{appt.slot.date}|{appt.slot.start_time:%H:%M}")
        return render(
            request,
            "appointments/confirmation_slip.html",
            {"appointment": appt, "payment": payment, "qr_base64": qr_data},
        )


class AppointmentCalendarView(PatientRequiredMixin, View):
    def get(self, request, reference):
        appt = get_object_or_404(
            Appointment.objects.select_related("doctor__user", "doctor__department", "slot"),
            reference=reference,
            patient=request.user.patient_profile,
        )
        start_dt = datetime.combine(appt.slot.date, appt.slot.start_time)
        end_dt = datetime.combine(appt.slot.date, appt.slot.end_time)
        ics = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "PRODID:-//Halcyon Clinic//Appointments//EN\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:{appt.reference}@halcyon.example\r\n"
            f"DTSTART;TZID=Asia/Kolkata:{start_dt:%Y%m%dT%H%M%S}\r\n"
            f"DTEND;TZID=Asia/Kolkata:{end_dt:%Y%m%dT%H%M%S}\r\n"
            f"SUMMARY:Appointment with {appt.doctor.full_name} ({appt.reference})\r\n"
            f"LOCATION:{appt.doctor.room}, Halcyon Clinic, Palakkad\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        resp = HttpResponse(ics, content_type="text/calendar")
        resp["Content-Disposition"] = f'attachment; filename="{appt.reference}.ics"'
        return resp


class MyAppointmentsView(PatientRequiredMixin, View):
    def get(self, request):
        patient = request.user.patient_profile
        tab = request.GET.get("tab", "all")
        q = (request.GET.get("q") or "").strip()
        qs = Appointment.objects.filter(patient=patient).select_related(
            "doctor__user", "doctor__department", "doctor__clinic", "slot"
        ).prefetch_related("payments")

        now = timezone.localtime(timezone.now())
        if tab == "upcoming":
            qs = qs.filter(status=Appointment.Status.CONFIRMED).filter(
                Q(slot__date__gt=now.date())
                | Q(slot__date=now.date(), slot__start_time__gte=now.time())
            )
        elif tab == "completed":
            qs = qs.filter(status=Appointment.Status.COMPLETED)
        elif tab == "cancelled":
            qs = qs.filter(status__in=[Appointment.Status.CANCELLED, Appointment.Status.NO_SHOW])

        if q:
            qs = qs.filter(Q(reference__icontains=q) | Q(doctor__user__full_name__icontains=q))

        rows = []
        tz = timezone.get_current_timezone()
        for a in qs:
            pay = a.payments.first()
            slot_dt = timezone.make_aware(datetime.combine(a.slot.date, a.slot.start_time), tz)
            rows.append(
                {
                    "appointment": a,
                    "payment": pay,
                    "can_cancel": can_patient_cancel(a, now=now),
                    "slot_passed": slot_dt <= now,
                    "clinic_phone": a.doctor.clinic.phone if a.doctor.clinic else "",
                    "refund_amount": pay.amount if (pay and pay.status == "paid") else 0,
                }
            )
        return render(
            request,
            "appointments/my_appointments.html",
            {"rows": rows, "tab": tab, "q": q, "total_count": Appointment.objects.filter(patient=patient).count()},
        )


class PatientCancelView(PatientRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference, patient=request.user.patient_profile)
        reason = (request.POST.get("reason") or "").strip()
        try:
            cancel_appointment(appt, request.user, reason=reason)
            messages.success(request, f"Appointment {appt.reference} cancelled and slot released.")
        except CancelWindowClosedError as exc:
            messages.error(request, str(exc))
        except InvalidStateError as exc:
            messages.error(request, str(exc))
        return redirect("appointments:my_appointments")


class DoctorTodayView(DoctorRequiredMixin, View):
    def get(self, request):
        doctor = getattr(request.user, "doctor_profile", None)
        today = timezone.localdate()
        if not doctor:
            return render(
                request,
                "appointments/doctor_today.html",
                {"doctor": None, "today": today, "timeline": [], "completed_count": 0, "waiting_count": 0, "coming_count": 0, "open_count": 0},
            )
        slots = list(
            Slot.objects.filter(doctor=doctor, date=today)
            .prefetch_related("appointments__patient")
            .order_by("start_time")
        )
        now = timezone.localtime(timezone.now())
        timeline = []
        completed_count = waiting_count = coming_count = open_count = 0
        selected_appt = None
        sel_ref = request.GET.get("selected")

        for s in slots:
            appt = s.appointments.filter(
                status__in=[Appointment.Status.CONFIRMED, Appointment.Status.COMPLETED, Appointment.Status.NO_SHOW]
            ).first()
            can_mark = can_mark_outcome(appt, now=now) if appt else False
            if appt:
                if appt.status == Appointment.Status.COMPLETED:
                    completed_count += 1
                elif appt.status == Appointment.Status.CONFIRMED:
                    if can_mark:
                        waiting_count += 1
                    else:
                        coming_count += 1
                if (sel_ref and appt.reference == sel_ref) or (not sel_ref and not selected_appt and can_mark):
                    selected_appt = appt
            elif s.status == Slot.Status.OPEN:
                open_count += 1

            timeline.append({"slot": s, "appointment": appt, "can_mark": can_mark})

        if not selected_appt:
            for item in timeline:
                if item["appointment"]:
                    selected_appt = item["appointment"]
                    break

        patient_history = []
        if selected_appt:
            patient_history = list(
                Appointment.objects.filter(doctor=doctor, patient=selected_appt.patient)
                .exclude(pk=selected_appt.pk)
                .select_related("slot")
                .order_by("-slot__date", "-slot__start_time")[:5]
            )

        return render(
            request,
            "appointments/doctor_today.html",
            {
                "doctor": doctor,
                "today": today,
                "timeline": timeline,
                "selected_appt": selected_appt,
                "selected_can_mark": can_mark_outcome(selected_appt, now=now) if selected_appt else False,
                "patient_history": patient_history,
                "completed_count": completed_count,
                "waiting_count": waiting_count,
                "coming_count": coming_count,
                "open_count": open_count,
            },
        )


class DoctorAllAppointmentsView(DoctorRequiredMixin, View):
    def get(self, request):
        doctor = request.user.doctor_profile
        date_str = request.GET.get("date") or ""
        qs = Appointment.objects.filter(doctor=doctor).select_related("patient", "slot").order_by(
            "-slot__date", "-slot__start_time"
        )
        if date_str:
            qs = qs.filter(slot__date=date_str)
        return render(request, "appointments/doctor_all.html", {"appointments": qs[:100], "date_filter": date_str})


class DoctorOutcomeView(DoctorRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference, doctor=request.user.doctor_profile)
        outcome = request.POST.get("outcome")
        try:
            mark_outcome(appt, outcome, request.user)
            messages.success(request, f"{appt.reference} marked as {outcome}.")
        except (TooEarlyError, InvalidStateError) as exc:
            messages.error(request, str(exc))
        return redirect("appointments:doctor_today")


class DoctorCancelView(DoctorRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference, doctor=request.user.doctor_profile)
        reason = (request.POST.get("reason") or "").strip() or "Cancelled by doctor"
        try:
            cancel_appointment(appt, request.user, reason=reason)
            messages.success(request, f"Appointment {appt.reference} cancelled and slot released.")
        except InvalidStateError as exc:
            messages.error(request, str(exc))
        next_url = request.POST.get("next") or ""
        if next_url.startswith("/doctor/"):
            return redirect(next_url)
        return redirect("appointments:doctor_today")


class DoctorNoteView(DoctorRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference, doctor=request.user.doctor_profile)
        notes = request.POST.get("doctor_notes", "")
        try:
            update_doctor_notes(appt, notes, request.user)
            messages.success(request, f"Saved visit comments for {appt.reference}.")
        except InvalidStateError as exc:
            messages.error(request, str(exc))
        next_url = request.POST.get("next") or ""
        if next_url.startswith("/doctor/"):
            return redirect(next_url)
        return redirect(f"/doctor/today/?selected={appt.reference}")


class DoctorPatientHistoryView(DoctorRequiredMixin, View):
    def get(self, request, patient_code):
        doctor = request.user.doctor_profile
        patient = get_object_or_404(PatientProfile, patient_code=patient_code)
        visits = (
            Appointment.objects.filter(doctor=doctor, patient=patient)
            .select_related("slot")
            .order_by("-slot__date", "-slot__start_time")
        )
        return render(
            request,
            "appointments/doctor_patient_history.html",
            {"doctor": doctor, "patient": patient, "visits": visits},
        )


class AdminAppointmentsView(AdminRequiredMixin, View):
    def get(self, request):
        clinic = get_user_clinic(request.user)
        qs = Appointment.objects.select_related("patient", "doctor__user", "doctor__department", "doctor__clinic", "slot").prefetch_related(
            "history"
        )
        doctors_qs = DoctorProfile.objects.all()
        if clinic:
            qs = qs.filter(doctor__clinic=clinic)
            doctors_qs = doctors_qs.filter(clinic=clinic)
        status_f = request.GET.get("status", "")
        doc_f = request.GET.get("doctor", "")
        q = (request.GET.get("q") or "").strip()
        if status_f:
            qs = qs.filter(status=status_f)
        if doc_f:
            qs = qs.filter(doctor_id=doc_f)
        if q:
            qs = qs.filter(
                Q(reference__icontains=q)
                | Q(patient__full_name__icontains=q)
                | Q(doctor__user__full_name__icontains=q)
            )

        appts = list(qs[:100])
        sel_ref = request.GET.get("selected")
        selected = next((a for a in appts if a.reference == sel_ref), appts[0] if appts else None)
        now = timezone.localtime(timezone.now())
        return render(
            request,
            "appointments/admin_appointments.html",
            {
                "appointments": appts,
                "selected": selected,
                "selected_can_mark": can_mark_outcome(selected, now=now) if selected else False,
                "doctors": doctors_qs,
                "status_f": status_f,
                "doc_f": doc_f,
                "q": q,
            },
        )


class AdminRescheduleView(AdminRequiredMixin, View):
    def get(self, request, reference):
        appt = get_object_or_404(Appointment.objects.select_related("patient", "doctor__user", "slot"), reference=reference)
        open_slots = (
            Slot.objects.bookable(include_within_hour=True)
            .filter(doctor=appt.doctor)
            .exclude(pk=appt.slot_id)
            .order_by("date", "start_time")[:30]
        )
        return render(
            request,
            "appointments/admin_reschedule.html",
            {"appointment": appt, "open_slots": open_slots},
        )

    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference)
        new_slot_id = request.POST.get("new_slot_id")
        reason = request.POST.get("reason", "")
        try:
            reschedule_appointment(appt, int(new_slot_id), request.user, reason)
            messages.success(request, f"Rescheduled {appt.reference}.")
            return redirect(f"/admin/appointments/?selected={appt.reference}")
        except (BookingError, ValueError, TypeError) as exc:
            messages.error(request, str(exc))
            return redirect("appointments:admin_reschedule", reference=reference)


class AdminCancelView(AdminRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference)
        reason = (request.POST.get("reason") or "Cancelled by reception").strip()
        try:
            cancel_appointment(appt, request.user, reason=reason)
            messages.success(request, f"{appt.reference} cancelled.")
        except InvalidStateError as exc:
            messages.error(request, str(exc))
        return redirect("appointments:admin_appointments")


class AdminOutcomeView(AdminRequiredMixin, View):
    def post(self, request, reference):
        appt = get_object_or_404(Appointment, reference=reference)
        outcome = request.POST.get("outcome")
        try:
            mark_outcome(appt, outcome, request.user)
            messages.success(request, f"{appt.reference} marked as {outcome}.")
        except (TooEarlyError, InvalidStateError) as exc:
            messages.error(request, str(exc))
        return redirect(f"/admin/appointments/?selected={appt.reference}")


class AdminBookView(AdminRequiredMixin, View):
    template_name = "appointments/admin_book.html"

    def get(self, request):
        clinic = get_user_clinic(request.user)
        doctors = DoctorProfile.objects.filter(is_active=True, department__is_active=True).select_related(
            "user", "department"
        )
        if clinic:
            doctors = doctors.filter(clinic=clinic)
        sel_doc_id = request.GET.get("doctor")
        sel_doc = doctors.filter(pk=sel_doc_id).first() if sel_doc_id else doctors.first()
        open_slots = (
            Slot.objects.bookable(include_within_hour=True)
            .filter(doctor=sel_doc)
            .order_by("date", "start_time")[:24]
            if sel_doc
            else []
        )
        return render(
            request,
            self.template_name,
            {
                "doctors": doctors,
                "selected_doctor": sel_doc,
                "open_slots": open_slots,
                "patients": PatientProfile.objects.all()[:50],
            },
        )

    def post(self, request):
        slot = get_object_or_404(Slot.objects.select_related("doctor"), pk=request.POST.get("slot_id"))
        patient_id = request.POST.get("patient_id")
        if patient_id:
            patient = get_object_or_404(PatientProfile, pk=patient_id)
        else:
            full_name = (request.POST.get("full_name") or "").strip()
            mobile = normalize_mobile(request.POST.get("mobile") or "")
            if not full_name or not mobile:
                messages.error(request, "Walk-in patient name and mobile are required.")
                return redirect("appointments:admin_book")
            patient, _ = PatientProfile.objects.get_or_create(
                mobile=mobile,
                defaults={
                    "patient_code": PatientProfile.generate_next_code(),
                    "full_name": full_name,
                    "gender": request.POST.get("gender", ""),
                    "walk_in": True,
                },
            )
        try:
            appt = confirm_booking(
                slot_id=slot.id,
                patient=patient,
                details={
                    "visit_type": request.POST.get("visit_type", "First consultation"),
                    "reason": request.POST.get("reason", ""),
                    "contact_mobile": patient.mobile,
                    "contact_email": patient.email or "",
                },
                booked_by=request.user,
                booked_via=Appointment.BookedVia.DESK,
            )
            create_desk_payment(appt)
            messages.success(request, f"Walk-in booking confirmed: {appt.reference}")
            return redirect("appointments:admin_slip", reference=appt.reference)
        except (SlotUnavailableError, OverlapError) as exc:
            messages.error(request, str(exc))
            return redirect(f"/admin/book/?doctor={slot.doctor_id}")


class AdminSlipView(AdminRequiredMixin, View):
    def get(self, request, reference):
        appt = get_object_or_404(
            Appointment.objects.select_related("patient", "doctor__user", "doctor__department", "slot"),
            reference=reference,
        )
        payment = appt.payments.order_by("-created_at").first()
        qr_data = _qr_base64(f"HALCYON|{appt.reference}|{appt.patient.patient_code}|{appt.slot.date}|{appt.slot.start_time:%H:%M}")
        return render(
            request,
            "appointments/confirmation_slip.html",
            {"appointment": appt, "payment": payment, "qr_base64": qr_data, "is_admin_slip": True},
        )
