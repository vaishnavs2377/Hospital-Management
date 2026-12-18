from datetime import date, time, timedelta
import pytest
from freezegun import freeze_time

from apps.accounts.models import User
from apps.directory.models import Department, DoctorProfile
from apps.directory.services import deactivate_department, deactivate_doctor
from apps.scheduling.models import Holiday, Leave, Slot, WorkingHours
from apps.scheduling.services import build_time_ruler_bars, generate_slots, release_expired_holds


@pytest.mark.django_db
def test_idempotent_slot_generation_skips_holidays_and_leave():
    dept = Department.objects.create(name="Cardiology")
    doc_user = User.objects.create_user(
        email="doc1@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Meera Raghavan", mobile="+91 98450 10001",
    )
    admin = User.objects.create_user(
        email="adm1@example.com", password="Password123!", role=User.Role.ADMIN,
        full_name="Divya Shetty", mobile="+91 98450 00001",
    )
    doc = DoctorProfile.objects.create(
        user=doc_user, department=dept, speciality="Cardiology",
        qualification="MD", experience_years=10, consultation_fee=900,
        room="Room 204", slot_minutes=30,
    )
    # Monday = 0, Tuesday = 1
    WorkingHours.objects.create(doctor=doc, weekday=0, start=time(9, 0), end=time(11, 0))
    WorkingHours.objects.create(doctor=doc, weekday=1, start=time(9, 0), end=time(11, 0))

    with freeze_time("2026-11-23 08:00:00+05:30"):  # Monday
        Holiday.objects.create(date=date(2026, 11, 24), name="Clinic Holiday")  # Tuesday
        Leave.objects.create(
            doctor=doc, from_date=date(2026, 11, 30), to_date=date(2026, 11, 30),
            full_day=True, reason="Conference", created_by=admin,
        )
        first = generate_slots(doctor=doc, days=10)
        second = generate_slots(doctor=doc, days=10)
        assert first > 0
        assert second == 0
        assert Slot.objects.filter(doctor=doc, date=date(2026, 11, 24)).count() == 0
        assert Slot.objects.filter(doctor=doc, date=date(2026, 11, 30)).count() == 0


@pytest.mark.django_db
def test_bookable_cutoff_time_ruler_and_soft_deactivation():
    dept = Department.objects.create(name="Dermatology")
    doc_user = User.objects.create_user(
        email="doc2@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Ananya Iyer", mobile="+91 98450 10003",
    )
    doc = DoctorProfile.objects.create(
        user=doc_user, department=dept, speciality="Dermatology",
        qualification="MD", experience_years=11, consultation_fee=800,
        room="Room 104", slot_minutes=30,
    )
    WorkingHours.objects.create(doctor=doc, weekday=1, start=time(9, 0), end=time(13, 0))

    with freeze_time("2026-11-24 10:15:00+05:30"):  # Tuesday
        generate_slots(doctor=doc, days=1)
        # 10:15 + 1h = 11:15 -> 11:30, 12:00, 12:30 are bookable online (3 slots)
        assert Slot.objects.bookable(include_within_hour=False).filter(doctor=doc, date=date(2026, 11, 24)).count() == 3
        # Admin desk includes 10:30, 11:00, 11:30, 12:00, 12:30 (5 slots)
        assert Slot.objects.bookable(include_within_hour=True).filter(doctor=doc, date=date(2026, 11, 24)).count() == 5

        # 30-min slots -> 2 bars per slot (8 slots * 2 = 16 bars)
        bars = build_time_ruler_bars(doc, date(2026, 11, 24))
        assert len(bars) == 16

        # Deactivate doctor -> vanishes from bookable, record remains
        deactivate_doctor(doc)
        assert Slot.objects.bookable().filter(doctor=doc).count() == 0
        assert DoctorProfile.objects.filter(pk=doc.pk).exists()

        # Reactivate and deactivate department
        doc.is_active = True
        doc.save()
        deactivate_department(dept)
        assert Slot.objects.bookable().filter(doctor=doc).count() == 0
