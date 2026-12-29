from datetime import date, time, timedelta
import pytest
from freezegun import freeze_time

from apps.accounts.models import User
from apps.appointments.models import Appointment, AppointmentHistory
from apps.appointments.services import (
    BookingError,
    TooEarlyError,
    confirm_booking,
    mark_outcome,
    reschedule_appointment,
)
from apps.directory.models import Department, DoctorProfile
from apps.patients.models import PatientProfile
from apps.scheduling.models import Slot


@pytest.mark.django_db
def test_doctor_outcome_guard_and_masked_phone(client):
    dept = Department.objects.create(name="Cardiology")
    d_user = User.objects.create_user(email="meera_t@example.com", password="Password123!", role=User.Role.DOCTOR, full_name="Dr. Meera", mobile="+91 98450 70001")
    doc = DoctorProfile.objects.create(user=d_user, department=dept, speciality="Cardiology", qualification="MD", experience_years=14, consultation_fee=900, room="204", slot_minutes=30)
    p_user = User.objects.create_user(email="pat_t@example.com", password="Password123!", role=User.Role.PATIENT, full_name="Imran", mobile="+91 98860 22123")
    pat = PatientProfile.objects.create(user=p_user, patient_code="P-0301", full_name="Imran", mobile="+91 98860 22123")
    slot = Slot.objects.create(doctor=doc, date=date(2026, 11, 24), start_time=time(10, 0), end_time=time(10, 30), status=Slot.Status.OPEN)

    with freeze_time("2026-11-24 08:30:00+05:30") as frozen:
        appt = confirm_booking(slot.id, pat, {"reason": "Follow-up"}, booked_by=p_user)
        # Before 10:00 -> TooEarlyError
        with pytest.raises(TooEarlyError):
            mark_outcome(appt, Appointment.Status.COMPLETED, d_user)

        # Doctor Today view shows masked phone (+91 98860 22xxx)
        client.force_login(d_user)
        resp = client.get("/doctor/today/")
        assert resp.status_code == 200
        assert b"+91 98860 22xxx" in resp.content
        assert client.get("/doctor/appointments/").status_code == 200
        assert client.get("/doctor/schedule/").status_code == 200
        assert client.get("/doctor/profile/").status_code == 200

        # Advance past 10:00 -> mark_outcome succeeds
        frozen.tick(delta=timedelta(hours=2))
        mark_outcome(appt, Appointment.Status.COMPLETED, d_user)
        appt.refresh_from_db()
        assert appt.status == Appointment.Status.COMPLETED


@pytest.mark.django_db
def test_admin_reschedule_and_walk_in_within_hour(client):
    dept = Department.objects.create(name="ENT")
    d_user = User.objects.create_user(email="kiran_t@example.com", password="Password123!", role=User.Role.DOCTOR, full_name="Dr. Kiran", mobile="+91 98450 80001")
    doc = DoctorProfile.objects.create(user=d_user, department=dept, speciality="ENT", qualification="MS", experience_years=12, consultation_fee=700, room="302", slot_minutes=30)
    adm = User.objects.create_user(email="divya_t@example.com", password="Password123!", role=User.Role.ADMIN, full_name="Divya", mobile="+91 98450 80002")
    pat = PatientProfile.objects.create(patient_code="P-0302", full_name="Deepak Rao", mobile="+91 98450 80003", walk_in=True)

    s1 = Slot.objects.create(doctor=doc, date=date(2026, 11, 25), start_time=time(9, 0), end_time=time(9, 30), status=Slot.Status.OPEN)
    s2 = Slot.objects.create(doctor=doc, date=date(2026, 11, 25), start_time=time(10, 0), end_time=time(10, 30), status=Slot.Status.OPEN)

    with freeze_time("2026-11-25 08:30:00+05:30"):
        client.force_login(adm)
        # Walk-in booking within 1 hour (08:30 for 09:00)
        resp = client.post("/admin/book/", {"patient_id": pat.id, "slot_id": s1.id, "reason": "Earache"})
        assert resp.status_code == 302
        appt = Appointment.objects.get(patient=pat)
        assert appt.payments.first().amount == 700
        assert appt.payments.first().booking_fee == 0

        # Reschedule requires reason
        with pytest.raises(BookingError):
            reschedule_appointment(appt, s2.id, adm, reason="")

        reschedule_appointment(appt, s2.id, adm, reason="Doctor requested earlier slot")
        s1.refresh_from_db()
        s2.refresh_from_db()
        appt.refresh_from_db()
        assert appt.status == Appointment.Status.CONFIRMED
        assert appt.slot_id == s2.id
        assert s1.status == Slot.Status.OPEN
        assert s2.status == Slot.Status.BOOKED
        assert AppointmentHistory.objects.filter(appointment=appt, from_slot=s1, to_slot=s2).exists()
        assert client.get("/admin/patients/").status_code == 200


@pytest.mark.django_db
def test_doctor_notes_history_leave_and_cancel(client):
    dept = Department.objects.create(name="General medicine")
    d_user = User.objects.create_user(email="doc_ext@example.com", password="Password123!", role=User.Role.DOCTOR, full_name="Dr. Bharat", mobile="+91 98450 90001")
    doc = DoctorProfile.objects.create(user=d_user, department=dept, speciality="Internal Medicine", qualification="MD", experience_years=12, consultation_fee=600, room="101", slot_minutes=30)
    p_user = User.objects.create_user(email="pat_ext@example.com", password="Password123!", role=User.Role.PATIENT, full_name="Ananya", mobile="+91 98450 90002")
    pat = PatientProfile.objects.create(user=p_user, patient_code="P-0309", full_name="Ananya", mobile="+91 98450 90002")
    s1 = Slot.objects.create(doctor=doc, date=date(2026, 12, 30), start_time=time(9, 0), end_time=time(9, 30), status=Slot.Status.OPEN)
    s2 = Slot.objects.create(doctor=doc, date=date(2026, 12, 30), start_time=time(10, 0), end_time=time(10, 30), status=Slot.Status.OPEN)

    appt = confirm_booking(s1.id, pat, {"reason": "Fever"}, booked_by=p_user)
    client.force_login(d_user)

    # Save doctor comment
    resp = client.post(f"/doctor/appointments/{appt.reference}/note/", {"doctor_notes": "Prescribed rest and hydration"})
    assert resp.status_code == 302
    appt.refresh_from_db()
    assert appt.doctor_notes == "Prescribed rest and hydration"

    # View patient history
    hist_resp = client.get(f"/doctor/patients/{pat.patient_code}/")
    assert hist_resp.status_code == 200
    assert b"Prescribed rest and hydration" in hist_resp.content

    # Mark leave -> detects clash with appt and blocks open slot s2
    leave_resp = client.post(
        "/doctor/schedule/",
        {"from_date": "2026-12-30", "to_date": "2026-12-30", "full_day": "on", "reason": "Conference"},
    )
    assert leave_resp.status_code == 200
    assert appt.reference.encode() in leave_resp.content
    s2.refresh_from_db()
    assert s2.status == Slot.Status.LEAVE

    # Doctor cancels appointment
    cancel_resp = client.post(f"/doctor/appointments/{appt.reference}/cancel/", {"reason": "Doctor on leave"})
    assert cancel_resp.status_code == 302
    appt.refresh_from_db()
    s1.refresh_from_db()
    assert appt.status == Appointment.Status.CANCELLED
    assert s1.status == Slot.Status.OPEN
