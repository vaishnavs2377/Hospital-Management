from datetime import datetime, timedelta
from django.apps import apps
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.directory.models import DoctorProfile
from .models import Holiday, Leave, Slot, WorkingHours


def _has_leave_overlap(leaves, day, slot_start, slot_end):
    for lv in leaves:
        if lv.from_date <= day <= lv.to_date:
            if lv.full_day:
                return True
            if lv.start_time and lv.end_time and not (slot_end <= lv.start_time or slot_start >= lv.end_time):
                return True
    return False


@transaction.atomic
def generate_slots(doctor=None, days=None):
    window = days if days is not None else getattr(settings, "BOOKING_WINDOW_DAYS", 30)
    today = timezone.localdate()
    end_date = today + timedelta(days=window)
    global_holidays = set(
        Holiday.objects.filter(clinic__isnull=True, date__gte=today, date__lte=end_date).values_list("date", flat=True)
    )

    doctors = (
        [doctor]
        if doctor is not None
        else list(DoctorProfile.objects.filter(is_active=True).select_related("department", "clinic"))
    )

    created_total = 0
    for doc in doctors:
        if not doc.is_active:
            continue
        clinic_holidays = set()
        if doc.clinic_id:
            clinic_holidays = set(
                Holiday.objects.filter(clinic_id=doc.clinic_id, date__gte=today, date__lte=end_date).values_list(
                    "date", flat=True
                )
            )
        holidays = global_holidays | clinic_holidays
        wh_map = {wh.weekday: wh for wh in WorkingHours.objects.filter(doctor=doc)}
        leaves = list(Leave.objects.filter(doctor=doc, to_date__gte=today, from_date__lte=end_date))
        to_create = []
        delta = timedelta(minutes=doc.slot_minutes)

        for offset in range(window + 1):
            day = today + timedelta(days=offset)
            if day in holidays:
                continue
            wh = wh_map.get(day.weekday())
            if not wh:
                continue
            cur = datetime.combine(day, wh.start)
            limit = datetime.combine(day, wh.end)
            while cur + delta <= limit:
                st = cur.time()
                et = (cur + delta).time()
                if not _has_leave_overlap(leaves, day, st, et):
                    to_create.append(
                        Slot(doctor=doc, date=day, start_time=st, end_time=et, status=Slot.Status.OPEN)
                    )
                cur += delta

        if to_create:
            existing_keys = set(
                Slot.objects.filter(doctor=doc, date__gte=today, date__lte=end_date).values_list(
                    "date", "start_time"
                )
            )
            new_only = [s for s in to_create if (s.date, s.start_time) not in existing_keys]
            if new_only:
                Slot.objects.bulk_create(new_only, ignore_conflicts=True)
                created_total += len(new_only)
    return created_total


@transaction.atomic
def release_expired_holds():
    now = timezone.now()
    return Slot.objects.filter(status=Slot.Status.HELD, held_until__lt=now).update(
        status=Slot.Status.OPEN, held_until=None, held_by=None
    )


def get_open_slots(doctor, target_date, include_within_hour=False):
    return (
        Slot.objects.bookable(include_within_hour=include_within_hour)
        .filter(doctor=doctor, date=target_date)
        .order_by("start_time")
    )


def get_leave_clashes(doctor, from_date, to_date, full_day=True, start_time=None, end_time=None):
    try:
        Appointment = apps.get_model("appointments", "Appointment")
    except LookupError:
        return []
    qs = Appointment.objects.filter(
        doctor=doctor,
        status="Confirmed",
        slot__date__gte=from_date,
        slot__date__lte=to_date,
    ).select_related("patient", "slot")
    if not full_day and start_time and end_time:
        qs = qs.filter(Q(slot__start_time__lt=end_time) & Q(slot__end_time__gt=start_time))
    return qs


@transaction.atomic
def add_leave(doctor, from_date, to_date, full_day, start_time, end_time, reason, actor, block_now=True):
    clashes = list(get_leave_clashes(doctor, from_date, to_date, full_day, start_time, end_time))
    if not block_now:
        return None, clashes

    leave = Leave.objects.create(
        doctor=doctor,
        from_date=from_date,
        to_date=to_date,
        full_day=full_day,
        start_time=None if full_day else start_time,
        end_time=None if full_day else end_time,
        reason=reason,
        created_by=actor,
    )
    slots_qs = Slot.objects.filter(
        doctor=doctor,
        date__gte=from_date,
        date__lte=to_date,
        status=Slot.Status.OPEN,
    )
    if not full_day and start_time and end_time:
        slots_qs = slots_qs.filter(Q(start_time__lt=end_time) & Q(end_time__gt=start_time))
    slots_qs.update(status=Slot.Status.LEAVE)
    return leave, clashes


def build_time_ruler_bars(doctor, target_date, selected_slot_id=None):
    """Always returns 15-minute tick bars; 30-min slots span 2 bars, 15-min slots span 1 bar."""
    slots = list(Slot.objects.filter(doctor=doctor, date=target_date).order_by("start_time"))
    if not slots:
        return []
    now = timezone.localtime(timezone.now())
    bars = []
    bars_per_slot = 2 if doctor.slot_minutes == 30 else 1
    for s in slots:
        state = s.status
        if s.status == Slot.Status.HELD and s.held_until and s.held_until < now:
            state = Slot.Status.OPEN
        if selected_slot_id and s.id == selected_slot_id:
            state = "selected"
        elif state in ("held",):
            state = "booked"
        for idx in range(bars_per_slot):
            tick_dt = datetime.combine(target_date, s.start_time) + timedelta(minutes=15 * idx)
            bars.append({"hour": tick_dt.minute == 0, "state": state, "time": tick_dt.strftime("%H:%M")})
    return bars
