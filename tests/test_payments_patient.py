import hashlib
import hmac
import json
from datetime import date, time, timedelta
import pytest
from django.core import mail
from freezegun import freeze_time

from apps.accounts.models import User
from apps.appointments.models import Appointment
from apps.appointments.services import CancelWindowClosedError, cancel_appointment, confirm_booking
from apps.directory.models import Department, DoctorProfile
from apps.patients.models import PatientProfile
from apps.payments.models import Payment, Refund
from apps.payments.services import create_desk_payment, create_payment_order, handle_gateway_webhook
from apps.scheduling.models import Slot


def _sign(payload_bytes: bytes) -> str:
    return hmac.new(b"dev-webhook-secret", payload_bytes, hashlib.sha256).hexdigest()


@pytest.mark.django_db(transaction=True)
def test_online_payment_webhook_idempotency_and_full_refund_cancel():
    dept = Department.objects.create(name="Cardiology")
    d_user = User.objects.create_user(
        email="d_pay@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Meera", mobile="+91 98450 50001",
    )
    doc = DoctorProfile.objects.create(
        user=d_user, department=dept, speciality="Cardiology",
        qualification="MD", experience_years=14, consultation_fee=900, room="204", slot_minutes=30,
    )
    p_user = User.objects.create_user(
        email="p_pay@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Kavya", mobile="+91 98450 50002",
    )
    patient = PatientProfile.objects.create(
        user=p_user, patient_code="P-0200", full_name="Kavya", mobile="+91 98450 50002", email="p_pay@example.com"
    )
    slot = Slot.objects.create(
        doctor=doc, date=date(2026, 11, 26), start_time=time(10, 30), end_time=time(11, 0), status=Slot.Status.OPEN
    )

    with freeze_time("2026-11-26 07:00:00+05:30") as frozen:
        payment = create_payment_order(slot.id, patient, {"reason": "Checkup"}, "upi", p_user)
        assert payment.amount == 930
        assert payment.booking_fee == 30

        raw = json.dumps({"order_id": payment.gateway_order_id, "payment_id": "pay_abc123", "status": "captured"}).encode()
        sig = _sign(raw)
        p_after = handle_gateway_webhook(raw, sig)
        assert p_after.status == Payment.Status.PAID
        assert p_after.appointment is not None

        # Replay webhook -> idempotent, still 1 appointment
        p_replay = handle_gateway_webhook(raw, sig)
        assert p_replay.id == p_after.id
        assert Appointment.objects.filter(slot=slot).count() == 1

        # Cancel >= 2h before (07:00 vs 10:30) -> full 930 refund_due
        cancel_appointment(p_after.appointment, p_user, reason="Changed plans")
        p_after.refresh_from_db()
        assert p_after.status == Payment.Status.REFUND_DUE
        assert Refund.objects.get(payment=p_after).amount == 930
        assert len(mail.outbox) >= 1


@pytest.mark.django_db
def test_late_webhook_after_hold_expired_creates_refund_due_and_2h_cancel_guard():
    dept = Department.objects.create(name="Dermatology")
    d_user = User.objects.create_user(
        email="d_late@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Ananya", mobile="+91 98450 60001",
    )
    doc = DoctorProfile.objects.create(
        user=d_user, department=dept, speciality="Dermatology",
        qualification="MD", experience_years=11, consultation_fee=800, room="104", slot_minutes=30,
    )
    u1 = User.objects.create_user(email="u1@example.com", password="Password123!", role=User.Role.PATIENT, full_name="P1", mobile="+91 98450 60002")
    u2 = User.objects.create_user(email="u2@example.com", password="Password123!", role=User.Role.PATIENT, full_name="P2", mobile="+91 98450 60003")
    p1 = PatientProfile.objects.create(user=u1, patient_code="P-0201", full_name="P1", mobile="+91 98450 60002")
    p2 = PatientProfile.objects.create(user=u2, patient_code="P-0202", full_name="P2", mobile="+91 98450 60003")

    slot = Slot.objects.create(
        doctor=doc, date=date(2026, 11, 26), start_time=time(11, 0), end_time=time(11, 30), status=Slot.Status.OPEN
    )

    with freeze_time("2026-11-26 08:00:00+05:30") as frozen:
        payment = create_payment_order(slot.id, p1, {"reason": "Rash"}, "upi", u1)
        frozen.tick(delta=timedelta(minutes=6))  # Hold expired
        appt2 = confirm_booking(slot.id, p2, {"reason": "Desk"}, booked_by=u2)
        desk_pay = create_desk_payment(appt2)
        assert desk_pay.booking_fee == 0
        assert desk_pay.amount == 800

        # Late webhook arrives for p1 -> refund_due, no double booking
        raw = json.dumps({"order_id": payment.gateway_order_id, "payment_id": "pay_late1", "status": "captured"}).encode()
        p_late = handle_gateway_webhook(raw, _sign(raw))
        assert p_late.status == Payment.Status.REFUND_DUE
        assert Refund.objects.filter(payment=p_late, status=Refund.Status.PENDING).exists()

        # Advance to 09:30 (< 2h before 11:00) -> patient cannot cancel
        frozen.tick(delta=timedelta(minutes=84))
        with pytest.raises(CancelWindowClosedError):
            cancel_appointment(appt2, u2, reason="Too late")
