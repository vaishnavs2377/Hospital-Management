from contextlib import nullcontext
from datetime import datetime, timedelta
import threading
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

_SQLITE_BOOKING_LOCK = threading.Lock()


def _booking_lock():
    return _SQLITE_BOOKING_LOCK if connection.vendor == "sqlite" else nullcontext()

from apps.audit.models import AuditLog
from apps.scheduling.models import Slot
from .models import Appointment, AppointmentHistory


class BookingError(Exception):
    pass


class SlotUnavailableError(BookingError):
    pass


class OverlapError(BookingError):
    pass


class CancelWindowClosedError(BookingError):
    pass


class InvalidStateError(BookingError):
    pass


class TooEarlyError(BookingError):
    pass


def generate_reference(slot_date):
    prefix = f"APT-{slot_date:%Y%m%d}-"
    last = (
        Appointment.objects.filter(reference__startswith=prefix)
        .order_by("-reference")
        .values_list("reference", flat=True)
        .first()
    )
    seq = int(last.split("-")[-1]) + 1 if last else 1
    return f"{prefix}{seq:04d}"


def check_overlap(patient, slot, exclude_appointment_id=None):
    qs = Appointment.objects.filter(
        patient=patient,
        status=Appointment.Status.CONFIRMED,
        slot__date=slot.date,
    )
    if exclude_appointment_id:
        qs = qs.exclude(pk=exclude_appointment_id)

    same_time = qs.filter(slot__start_time=slot.start_time).exists()
    if same_time:
        raise OverlapError(f"You already have an appointment on {slot.date} at {slot.start_time:%H:%M}.")

    same_doc_day = qs.filter(doctor=slot.doctor).exists()
    if same_doc_day:
        raise OverlapError(
            f"You already have an appointment with {slot.doctor.full_name} on {slot.date}."
        )


def hold_slot(slot_id, user):
    with _booking_lock():
        with transaction.atomic():
            now = timezone.now()
            try:
                slot = Slot.objects.select_for_update().select_related("doctor", "doctor__department").get(pk=slot_id)
            except Slot.DoesNotExist:
                raise SlotUnavailableError("Selected slot does not exist.")

            if not slot.doctor.is_active or not slot.doctor.department.show_for_booking:
                raise SlotUnavailableError("This doctor is not currently accepting bookings.")

            is_open = slot.status == Slot.Status.OPEN
            is_expired_hold = slot.status == Slot.Status.HELD and slot.held_until and slot.held_until < now
            is_own_hold = slot.status == Slot.Status.HELD and slot.held_by_id == user.id

            if not (is_open or is_expired_hold or is_own_hold):
                raise SlotUnavailableError("This time was just taken.")

            hold_minutes = getattr(settings, "SLOT_HOLD_MINUTES", 5)
            slot.status = Slot.Status.HELD
            slot.held_until = now + timedelta(minutes=hold_minutes)
            slot.held_by = user
            slot.save(update_fields=["status", "held_until", "held_by"])
            return slot


def confirm_booking(
    slot_id,
    patient,
    details,
    booked_by,
    booked_via=Appointment.BookedVia.ONLINE,
):
    with _booking_lock():
        with transaction.atomic():
            now = timezone.now()
            try:
                slot = Slot.objects.select_for_update().select_related("doctor", "doctor__department").get(pk=slot_id)
            except Slot.DoesNotExist:
                raise SlotUnavailableError("Selected slot does not exist.")

            if not slot.doctor.is_active or not slot.doctor.department.show_for_booking:
                raise SlotUnavailableError("This doctor is not accepting bookings.")

            is_open = slot.status == Slot.Status.OPEN
            is_expired_hold = slot.status == Slot.Status.HELD and slot.held_until and slot.held_until < now
            is_own_valid_hold = (
                slot.status == Slot.Status.HELD
                and slot.held_by_id == booked_by.id
                and (slot.held_until is None or slot.held_until >= now)
            )

            if not (is_open or is_expired_hold or is_own_valid_hold):
                raise SlotUnavailableError("This time was just taken.")

            check_overlap(patient, slot)

            ref = generate_reference(slot.date)
            try:
                appt = Appointment.objects.create(
                    reference=ref,
                    patient=patient,
                    doctor=slot.doctor,
                    slot=slot,
                    status=Appointment.Status.CONFIRMED,
                    visit_type=details.get("visit_type", "First consultation"),
                    reason=details.get("reason", ""),
                    contact_mobile=details.get("contact_mobile", patient.mobile),
                    contact_email=details.get("contact_email", patient.email or ""),
                    booked_by=booked_by,
                    booked_via=booked_via,
                )
            except IntegrityError as exc:
                raise SlotUnavailableError("This time was just taken.") from exc

            slot.status = Slot.Status.BOOKED
            slot.held_until = None
            slot.held_by = None
            slot.save(update_fields=["status", "held_until", "held_by"])

            AppointmentHistory.objects.create(
                appointment=appt,
                from_status="",
                to_status=Appointment.Status.CONFIRMED,
                to_slot=slot,
                changed_by=booked_by,
                actor_role=booked_by.role,
                remark="Walk-in booking" if booked_via == Appointment.BookedVia.DESK else "Booked online",
            )
            AuditLog.objects.create(
                entity_type="Appointment",
                entity_id=appt.reference,
                action="created",
                from_state="",
                to_state=Appointment.Status.CONFIRMED,
                actor_user=booked_by,
                actor_name=booked_by.full_name,
                actor_role=booked_by.role,
                remarks=f"Slot {slot.date} {slot.start_time:%H:%M}",
            )
            return appt


def can_patient_cancel(appointment, now=None):
    if appointment.status != Appointment.Status.CONFIRMED:
        return False
    now = timezone.localtime(now or timezone.now())
    slot_dt = timezone.make_aware(
        datetime.combine(appointment.slot.date, appointment.slot.start_time),
        timezone.get_current_timezone(),
    )
    cutoff_hours = getattr(settings, "PATIENT_CANCEL_CUTOFF_HOURS", 2)
    return now <= (slot_dt - timedelta(hours=cutoff_hours))


def cancel_appointment(appointment, actor, reason=""):
    from apps.notifications.services import send_cancellation_email
    from apps.payments.models import Payment, Refund

    with _booking_lock():
        with transaction.atomic():
            appt = Appointment.objects.select_for_update().select_related("slot", "patient", "doctor__user").get(pk=appointment.pk)
            if actor.role == "doctor" and appt.doctor.user_id != actor.id:
                raise InvalidStateError("You can only cancel your own appointments.")
            if appt.status != Appointment.Status.CONFIRMED:
                raise InvalidStateError("Only confirmed appointments can be cancelled.")

            if actor.role == "patient" and not can_patient_cancel(appt):
                raise CancelWindowClosedError(
                    "You can cancel up to 2 hours before the slot starts. After that, call reception."
                )

            slot = Slot.objects.select_for_update().get(pk=appt.slot_id)
            appt.status = Appointment.Status.CANCELLED
            appt.cancelled_reason = reason or ""
            appt.save(update_fields=["status", "cancelled_reason"])

            if slot.status == Slot.Status.BOOKED:
                slot.status = Slot.Status.OPEN
                slot.save(update_fields=["status"])

            refund_amount = 0
            paid_payment = appt.payments.filter(status=Payment.Status.PAID).first()
            if paid_payment:
                paid_payment.status = Payment.Status.REFUND_DUE
                paid_payment.save(update_fields=["status"])
                Refund.objects.get_or_create(
                    payment=paid_payment,
                    defaults={"amount": paid_payment.amount, "reason": reason or "Appointment cancelled"},
                )
                refund_amount = paid_payment.amount

            AppointmentHistory.objects.create(
                appointment=appt,
                from_status=Appointment.Status.CONFIRMED,
                to_status=Appointment.Status.CANCELLED,
                from_slot=slot,
                changed_by=actor,
                actor_role=actor.role,
                remark=reason or "Cancelled",
            )
            AuditLog.objects.create(
                entity_type="Appointment",
                entity_id=appt.reference,
                action="cancelled",
                from_state=Appointment.Status.CONFIRMED,
                to_state=Appointment.Status.CANCELLED,
                actor_user=actor,
                actor_name=actor.full_name,
                actor_role=actor.role,
                remarks=reason or "Cancelled",
            )
            transaction.on_commit(lambda: send_cancellation_email(appt, refund_amount=refund_amount))
            return appt


def can_mark_outcome(appointment, now=None):
    if appointment.status != Appointment.Status.CONFIRMED:
        return False
    now = timezone.localtime(now or timezone.now())
    slot_dt = timezone.make_aware(
        datetime.combine(appointment.slot.date, appointment.slot.start_time),
        timezone.get_current_timezone(),
    )
    return now >= slot_dt


def mark_outcome(appointment, outcome, actor):
    if outcome not in (Appointment.Status.COMPLETED, Appointment.Status.NO_SHOW):
        raise InvalidStateError("Invalid outcome.")
    with _booking_lock():
        with transaction.atomic():
            appt = Appointment.objects.select_for_update().select_related("slot", "doctor__user").get(pk=appointment.pk)
            if actor.role == "doctor" and appt.doctor.user_id != actor.id:
                raise InvalidStateError("You can only update your own appointments.")
            if appt.status != Appointment.Status.CONFIRMED:
                raise InvalidStateError("Only confirmed appointments can be marked.")
            if not can_mark_outcome(appt):
                raise TooEarlyError("Outcome buttons unlock only once the slot start time has passed.")

            appt.status = outcome
            appt.save(update_fields=["status"])
            AppointmentHistory.objects.create(
                appointment=appt,
                from_status=Appointment.Status.CONFIRMED,
                to_status=outcome,
                from_slot=appt.slot,
                to_slot=appt.slot,
                changed_by=actor,
                actor_role=actor.role,
                remark=f"Marked {outcome}",
            )
            AuditLog.objects.create(
                entity_type="Appointment",
                entity_id=appt.reference,
                action="outcome_marked",
                from_state=Appointment.Status.CONFIRMED,
                to_state=outcome,
                actor_user=actor,
                actor_name=actor.full_name,
                actor_role=actor.role,
                remarks=f"Slot {appt.slot.date} {appt.slot.start_time:%H:%M}",
            )
            return appt


def update_doctor_notes(appointment, notes, actor):
    if actor.role != "doctor" or appointment.doctor.user_id != actor.id:
        raise InvalidStateError("You can only add comments to your own appointments.")
    cleaned = (notes or "").strip()
    appointment.doctor_notes = cleaned
    appointment.save(update_fields=["doctor_notes"])
    AuditLog.objects.create(
        entity_type="Appointment",
        entity_id=appointment.reference,
        action="doctor_note_updated",
        from_state=appointment.status,
        to_state=appointment.status,
        actor_user=actor,
        actor_name=actor.full_name,
        actor_role=actor.role,
        remarks=cleaned[:250] or "Cleared note",
    )
    return appointment


def mark_overdue_appointments_noshow(before_date=None):
    """Auto-mark unactioned Confirmed appointments from past dates as No-show."""
    cutoff_date = before_date or timezone.localdate()
    overdue_ids = list(
        Appointment.objects.filter(
            status=Appointment.Status.CONFIRMED,
            slot__date__lt=cutoff_date,
        ).values_list("pk", flat=True)
    )
    updated = 0
    for pk in overdue_ids:
        with _booking_lock():
            with transaction.atomic():
                appt = Appointment.objects.select_for_update().select_related("slot").get(pk=pk)
                if appt.status != Appointment.Status.CONFIRMED or appt.slot.date >= cutoff_date:
                    continue
                appt.status = Appointment.Status.NO_SHOW
                appt.save(update_fields=["status"])
                AppointmentHistory.objects.create(
                    appointment=appt,
                    from_status=Appointment.Status.CONFIRMED,
                    to_status=Appointment.Status.NO_SHOW,
                    from_slot=appt.slot,
                    to_slot=appt.slot,
                    changed_by=None,
                    actor_role="system",
                    remark="Auto-marked No-show after appointment date passed",
                )
                AuditLog.objects.create(
                    entity_type="Appointment",
                    entity_id=appt.reference,
                    action="auto_noshow",
                    from_state=Appointment.Status.CONFIRMED,
                    to_state=Appointment.Status.NO_SHOW,
                    actor_user=None,
                    actor_name="System",
                    actor_role="system",
                    remarks=f"Slot {appt.slot.date} {appt.slot.start_time:%H:%M}",
                )
                updated += 1
    return updated


def reschedule_appointment(appointment, new_slot_id, actor, reason):
    from apps.notifications.services import send_reschedule_email

    reason = (reason or "").strip()
    if not reason:
        raise BookingError("A reason is required to reschedule an appointment.")

    with _booking_lock():
        with transaction.atomic():
            appt = Appointment.objects.select_for_update().select_related("patient", "doctor", "slot").get(pk=appointment.pk)
            if appt.status != Appointment.Status.CONFIRMED:
                raise InvalidStateError("Only confirmed appointments can be rescheduled.")

            old_slot_id = appt.slot_id
            if old_slot_id == new_slot_id:
                raise SlotUnavailableError("Choose a different slot.")

            # Lock both slots in ascending ID order to prevent deadlocks
            ids = sorted([old_slot_id, new_slot_id])
            locked = {s.id: s for s in Slot.objects.select_for_update().filter(id__in=ids)}
            old_slot = locked.get(old_slot_id)
            new_slot = locked.get(new_slot_id)
            if not new_slot:
                raise SlotUnavailableError("Target slot does not exist.")
            if new_slot.doctor_id != appt.doctor_id:
                raise BookingError("Reschedule is same-doctor only. Cancel and rebook to change doctor.")

            now = timezone.now()
            is_open = new_slot.status == Slot.Status.OPEN
            is_expired_hold = new_slot.status == Slot.Status.HELD and new_slot.held_until and new_slot.held_until < now
            if not (is_open or is_expired_hold):
                raise SlotUnavailableError("Selected slot is no longer available.")

            check_overlap(appt.patient, new_slot, exclude_appointment_id=appt.id)

            old_slot.status = Slot.Status.OPEN
            old_slot.save(update_fields=["status"])

            new_slot.status = Slot.Status.BOOKED
            new_slot.held_until = None
            new_slot.held_by = None
            new_slot.save(update_fields=["status", "held_until", "held_by"])

            appt.slot = new_slot
            appt.save(update_fields=["slot"])

            AppointmentHistory.objects.create(
                appointment=appt,
                from_status=Appointment.Status.CONFIRMED,
                to_status=Appointment.Status.CONFIRMED,
                from_slot=old_slot,
                to_slot=new_slot,
                changed_by=actor,
                actor_role=actor.role,
                remark=reason,
            )
            AuditLog.objects.create(
                entity_type="Appointment",
                entity_id=appt.reference,
                action="rescheduled",
                from_state=f"{old_slot.date} {old_slot.start_time:%H:%M}",
                to_state=f"{new_slot.date} {new_slot.start_time:%H:%M}",
                actor_user=actor,
                actor_name=actor.full_name,
                actor_role=actor.role,
                remarks=reason,
            )
            transaction.on_commit(lambda: send_reschedule_email(appt, old_slot, new_slot, reason))
            return appt
