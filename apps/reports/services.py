from datetime import timedelta
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.directory.models import DoctorProfile
from apps.payments.models import Refund
from apps.scheduling.models import Leave, Slot


def build_report(date_from, date_to, doctor=None, department=None):
    appt_qs = Appointment.objects.filter(slot__date__gte=date_from, slot__date__lte=date_to)
    slot_qs = Slot.objects.filter(date__gte=date_from, date__lte=date_to)
    if doctor:
        appt_qs = appt_qs.filter(doctor=doctor)
        slot_qs = slot_qs.filter(doctor=doctor)
    if department:
        appt_qs = appt_qs.filter(doctor__department=department)
        slot_qs = slot_qs.filter(doctor__department=department)

    total = appt_qs.count()
    completed = appt_qs.filter(status=Appointment.Status.COMPLETED).count()
    cancelled = appt_qs.filter(status=Appointment.Status.CANCELLED).count()
    no_show = appt_qs.filter(status=Appointment.Status.NO_SHOW).count()
    upcoming = appt_qs.filter(status=Appointment.Status.CONFIRMED).count()

    cancellation_rate = round((cancelled / total) * 100, 1) if total else 0.0
    denom_ns = completed + no_show
    no_show_rate = round((no_show / denom_ns) * 100, 1) if denom_ns else 0.0

    bookable_slots = slot_qs.exclude(status__in=[Slot.Status.BLOCKED, Slot.Status.LEAVE]).count()
    booked_slots = slot_qs.filter(status=Slot.Status.BOOKED).count()
    slot_use = round((booked_slots / bookable_slots) * 100, 1) if bookable_slots else 0.0

    # Doctor workload table
    doctors = DoctorProfile.objects.filter(is_active=True).select_related("user", "department")
    if doctor:
        doctors = doctors.filter(pk=doctor.pk)
    if department:
        doctors = doctors.filter(department=department)

    workload = []
    for d in doctors:
        d_appts = appt_qs.filter(doctor=d)
        d_slots = slot_qs.filter(doctor=d).exclude(status__in=[Slot.Status.BLOCKED, Slot.Status.LEAVE]).count()
        d_booked = d_appts.exclude(status=Appointment.Status.CANCELLED).count()
        workload.append(
            {
                "doctor": d,
                "booked": d_booked,
                "completed": d_appts.filter(status=Appointment.Status.COMPLETED).count(),
                "cancelled": d_appts.filter(status=Appointment.Status.CANCELLED).count(),
                "no_show": d_appts.filter(status=Appointment.Status.NO_SHOW).count(),
                "coming_up": d_appts.filter(status=Appointment.Status.CONFIRMED).count(),
                "slot_use": round((d_booked / d_slots) * 100) if d_slots else 0,
            }
        )

    return {
        "total": total,
        "completed": completed,
        "cancelled": cancelled,
        "no_show": no_show,
        "upcoming": upcoming,
        "cancellation_rate": cancellation_rate,
        "no_show_rate": no_show_rate,
        "booked_slots": booked_slots,
        "bookable_slots": bookable_slots,
        "slot_use": slot_use,
        "workload": workload,
    }


def get_needs_attention():
    today = timezone.localdate()
    alerts = []

    # 1. Leave clashes
    for lv in Leave.objects.filter(to_date__gte=today).select_related("doctor__user"):
        clash_cnt = Appointment.objects.filter(
            doctor=lv.doctor,
            status=Appointment.Status.CONFIRMED,
            slot__date__gte=lv.from_date,
            slot__date__lte=lv.to_date,
        ).count()
        if clash_cnt:
            alerts.append(
                {
                    "title": f"Leave clash, {lv.doctor.full_name}",
                    "detail": f"{clash_cnt} booked patient(s) fall on {lv.from_date}.",
                    "cta_url": "/admin/appointments/",
                    "cta_label": "Review bookings",
                }
            )

    # 2. Expiring 30-day slot horizon
    max_slot_date = Slot.objects.aggregate(m=Max("date"))["m"]
    if not max_slot_date or max_slot_date < today + timedelta(days=7):
        alerts.append(
            {
                "title": f"Slots end on {max_slot_date or today}",
                "detail": "Generate the next 30 days.",
                "cta_url": "/admin/schedule/",
                "cta_label": "Generate slots",
            }
        )

    # 3. Pending refunds
    pending_refunds = Refund.objects.filter(status=Refund.Status.PENDING)
    if pending_refunds.exists():
        total_ref = sum(r.amount for r in pending_refunds)
        alerts.append(
            {
                "title": f"{pending_refunds.count()} refund(s) waiting",
                "detail": f"₹{total_ref:,} from cancellations.",
                "cta_url": "/admin/payments/?status=refund_due",
                "cta_label": "Open payments",
            }
        )
    return alerts
