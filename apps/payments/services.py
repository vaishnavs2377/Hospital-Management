import hashlib
import hmac
import json
import uuid
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.appointments.services import SlotUnavailableError, confirm_booking, hold_slot
from apps.audit.models import AuditLog
from apps.notifications.services import send_booking_confirmation
from apps.scheduling.models import Slot
from .models import Payment, Refund


class GatewaySignatureError(Exception):
    pass


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    secret = (getattr(settings, "GATEWAY_WEBHOOK_SECRET", "") or "dev-webhook-secret").encode("utf-8")
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


@transaction.atomic
def create_payment_order(slot_id, patient, details, method, user):
    slot = hold_slot(slot_id, user)
    consult_fee = slot.doctor.consultation_fee
    booking_fee = getattr(settings, "BOOKING_FEE_INR", 30)
    total = consult_fee + booking_fee

    order_id = f"order_{uuid.uuid4().hex[:14]}"
    if getattr(settings, "GATEWAY_KEY_ID", "") and getattr(settings, "GATEWAY_KEY_SECRET", ""):
        try:
            import razorpay

            client = razorpay.Client(auth=(settings.GATEWAY_KEY_ID, settings.GATEWAY_KEY_SECRET))
            rz_order = client.order.create({"amount": total * 100, "currency": "INR", "payment_capture": 1})
            order_id = rz_order.get("id", order_id)
        except Exception:
            pass

    payment = Payment.objects.create(
        patient=patient,
        slot=slot,
        amount=total,
        consultation_fee=consult_fee,
        booking_fee=booking_fee,
        method=method,
        status=Payment.Status.PENDING,
        gateway_order_id=order_id,
        draft_details=details,
    )
    return payment


@transaction.atomic
def create_desk_payment(appointment):
    fee = appointment.doctor.consultation_fee
    return Payment.objects.create(
        appointment=appointment,
        patient=appointment.patient,
        slot=appointment.slot,
        amount=fee,
        consultation_fee=fee,
        booking_fee=0,  # No ₹30 online fee for desk/walk-in bookings
        method=Payment.Method.DESK,
        status=Payment.Status.PAY_AT_DESK,
    )


@transaction.atomic
def handle_gateway_webhook(raw_body: bytes, signature: str):
    if not verify_webhook_signature(raw_body, signature):
        raise GatewaySignatureError("Invalid webhook signature.")

    payload = json.loads(raw_body.decode("utf-8"))
    order_id = payload.get("order_id")
    gw_payment_id = payload.get("payment_id")
    event_status = payload.get("status", "captured")

    payment = Payment.objects.select_for_update().select_related("patient__user", "slot").get(
        gateway_order_id=order_id
    )

    # Idempotency guard
    if payment.status == Payment.Status.PAID or (
        gw_payment_id and Payment.objects.filter(gateway_payment_id=gw_payment_id).exists()
    ):
        return payment

    if event_status == "failed":
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status"])
        return payment

    payment.gateway_payment_id = gw_payment_id or f"pay_{uuid.uuid4().hex[:12]}"
    payment.gateway_reference = payload.get("reference") or payment.gateway_payment_id
    payment.paid_at = timezone.now()

    user = payment.patient.user or payment.slot.held_by
    try:
        appt = confirm_booking(
            slot_id=payment.slot_id,
            patient=payment.patient,
            details=payment.draft_details or {},
            booked_by=user,
            booked_via=Appointment.BookedVia.ONLINE,
        )
        payment.appointment = appt
        payment.status = Payment.Status.PAID
        payment.save(update_fields=["appointment", "status", "gateway_payment_id", "gateway_reference", "paid_at"])
        transaction.on_commit(lambda: send_booking_confirmation(appt))
        return payment
    except SlotUnavailableError:
        # Hold expired and slot was taken by someone else -> never double-book
        auto_refund = getattr(settings, "AUTO_REFUND", False)
        if auto_refund:
            payment.status = Payment.Status.REFUNDED
            payment.save(update_fields=["status", "gateway_payment_id", "gateway_reference", "paid_at"])
            Refund.objects.create(
                payment=payment,
                amount=payment.amount,
                status=Refund.Status.PROCESSED,
                reason="Auto-refund: slot taken after hold expired",
                processed_at=timezone.now(),
                gateway_refund_id=f"rfnd_{uuid.uuid4().hex[:12]}",
            )
        else:
            payment.status = Payment.Status.REFUND_DUE
            payment.save(update_fields=["status", "gateway_payment_id", "gateway_reference", "paid_at"])
            Refund.objects.create(
                payment=payment,
                amount=payment.amount,
                status=Refund.Status.PENDING,
                reason="Late payment after hold expired; slot already booked",
            )
        AuditLog.objects.create(
            entity_type="Payment",
            entity_id=str(payment.id),
            action="late_webhook_refund",
            from_state="pending",
            to_state=payment.status,
            actor_name="Gateway Webhook",
            actor_role="system",
            remarks=f"Slot {payment.slot_id} unavailable; refund created for ₹{payment.amount}",
        )
        return payment


@transaction.atomic
def mark_desk_payment_received(payment, actor):
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.PAY_AT_DESK:
        return payment
    payment.status = Payment.Status.PAID
    payment.paid_at = timezone.now()
    payment.gateway_reference = f"DESK-{payment.id:05d}"
    payment.save(update_fields=["status", "paid_at", "gateway_reference"])
    AuditLog.objects.create(
        entity_type="Payment",
        entity_id=str(payment.id),
        action="desk_received",
        from_state=Payment.Status.PAY_AT_DESK,
        to_state=Payment.Status.PAID,
        actor_user=actor,
        actor_name=actor.full_name,
        actor_role=actor.role,
        remarks=f"Collected ₹{payment.amount} at desk",
    )
    return payment


@transaction.atomic
def issue_refund(payment, actor, reason="Cancelled"):
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    refund, _ = Refund.objects.get_or_create(
        payment=payment,
        defaults={"amount": payment.amount, "reason": reason},
    )
    if refund.status == Refund.Status.PROCESSED:
        return refund
    refund.status = Refund.Status.PROCESSED
    refund.processed_by = actor
    refund.processed_at = timezone.now()
    refund.gateway_refund_id = f"rfnd_{uuid.uuid4().hex[:12]}"
    refund.save(update_fields=["status", "processed_by", "processed_at", "gateway_refund_id"])

    payment.status = Payment.Status.REFUNDED
    payment.save(update_fields=["status"])
    AuditLog.objects.create(
        entity_type="Refund",
        entity_id=str(refund.id),
        action="refund_processed",
        from_state="refund_due",
        to_state="refunded",
        actor_user=actor,
        actor_name=actor.full_name,
        actor_role=actor.role,
        remarks=f"Refunded ₹{refund.amount} ({refund.gateway_refund_id})",
    )
    return refund
