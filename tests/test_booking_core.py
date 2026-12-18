from datetime import date, time
from concurrent.futures import ThreadPoolExecutor
import pytest
from django.db import close_old_connections
from freezegun import freeze_time

from apps.accounts.models import User
from apps.appointments.models import Appointment, AppointmentHistory
from apps.appointments.services import (
    OverlapError,
    SlotUnavailableError,
    confirm_booking,
    hold_slot,
)
from apps.audit.models import AuditLog
from apps.directory.models import Department, DoctorProfile
from apps.patients.models import PatientProfile
from apps.scheduling.models import Slot, WorkingHours
from apps.scheduling.services import generate_slots


@pytest.mark.django_db
def test_overlap_checks_and_hold_blocks_everyone():
    dept = Department.objects.create(name="Cardiology")
    doc_user1 = User.objects.create_user(
        email="d1@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Meera", mobile="+91 98450 10001",
    )
    doc_user2 = User.objects.create_user(
        email="d2@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Arjun", mobile="+91 98450 10002",
    )
    doc1 = DoctorProfile.objects.create(
        user=doc_user1, department=dept, speciality="Cardiology",
        qualification="MD", experience_years=10, consultation_fee=900, room="204", slot_minutes=30,
    )
    doc2 = DoctorProfile.objects.create(
        user=doc_user2, department=dept, speciality="Cardiology",
        qualification="MD", experience_years=9, consultation_fee=600, room="201", slot_minutes=30,
    )
    u_pat1 = User.objects.create_user(
        email="p1@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Kavya", mobile="+91 98450 11111",
    )
    u_pat2 = User.objects.create_user(
        email="p2@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Imran", mobile="+91 98450 22222",
    )
    p1 = PatientProfile.objects.create(user=u_pat1, patient_code="P-0001", full_name="Kavya", mobile="+91 98450 11111")
    p2 = PatientProfile.objects.create(user=u_pat2, patient_code="P-0002", full_name="Imran", mobile="+91 98450 22222")

    WorkingHours.objects.create(doctor=doc1, weekday=1, start=time(9, 0), end=time(11, 0))
    WorkingHours.objects.create(doctor=doc2, weekday=1, start=time(9, 0), end=time(11, 0))

    with freeze_time("2026-11-24 07:00:00+05:30"):
        generate_slots(days=1)
        s1 = Slot.objects.get(doctor=doc1, date=date(2026, 11, 24), start_time=time(9, 0))
        s1_later = Slot.objects.get(doctor=doc1, date=date(2026, 11, 24), start_time=time(9, 30))
        s2_same_time = Slot.objects.get(doctor=doc2, date=date(2026, 11, 24), start_time=time(9, 0))

        # Hold blocks everyone else
        hold_slot(s1.id, u_pat1)
        with pytest.raises(SlotUnavailableError):
            hold_slot(s1.id, u_pat2)

        # Confirm for p1
        appt = confirm_booking(s1.id, p1, {"reason": "Checkup"}, booked_by=u_pat1)
        assert appt.reference.startswith("APT-20261124-")
        assert AppointmentHistory.objects.filter(appointment=appt).count() == 1
        assert AuditLog.objects.filter(entity_id=appt.reference).count() == 1

        # Same patient + same doctor + same day -> blocked
        with pytest.raises(OverlapError):
            confirm_booking(s1_later.id, p1, {"reason": "Again"}, booked_by=u_pat1)

        # Same patient + same date + same time -> blocked
        with pytest.raises(OverlapError):
            confirm_booking(s2_same_time.id, p1, {"reason": "Parallel"}, booked_by=u_pat1)


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirm_booking_prevents_double_booking():
    dept = Department.objects.create(name="ENT")
    doc_user = User.objects.create_user(
        email="doc_ent@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Kiran", mobile="+91 98450 30001",
    )
    doc = DoctorProfile.objects.create(
        user=doc_user, department=dept, speciality="ENT",
        qualification="MS", experience_years=12, consultation_fee=700, room="302", slot_minutes=30,
    )
    u1 = User.objects.create_user(
        email="c1@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Patient One", mobile="+91 98450 30002",
    )
    u2 = User.objects.create_user(
        email="c2@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Patient Two", mobile="+91 98450 30003",
    )
    p1 = PatientProfile.objects.create(user=u1, patient_code="P-0010", full_name="Patient One", mobile="+91 98450 30002")
    p2 = PatientProfile.objects.create(user=u2, patient_code="P-0011", full_name="Patient Two", mobile="+91 98450 30003")

    slot = Slot.objects.create(
        doctor=doc, date=date(2026, 11, 26), start_time=time(10, 0), end_time=time(10, 30), status=Slot.Status.OPEN
    )

    def attempt(patient, user):
        close_old_connections()
        try:
            appt = confirm_booking(slot.id, patient, {"reason": "Ear pain"}, booked_by=user)
            return ("ok", appt.reference)
        except SlotUnavailableError:
            return ("taken", None)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(attempt, p1, u1)
        f2 = pool.submit(attempt, p2, u2)
        results = [f1.result(), f2.result()]

    statuses = sorted(r[0] for r in results)
    assert statuses == ["ok", "taken"]
    assert Appointment.objects.filter(slot=slot, status=Appointment.Status.CONFIRMED).count() == 1
