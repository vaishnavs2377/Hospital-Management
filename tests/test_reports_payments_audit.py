from datetime import date, time
import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command

from apps.accounts.models import User
from apps.appointments.models import Appointment, AppointmentHistory
from apps.appointments.services import cancel_appointment, confirm_booking, mark_outcome
from apps.audit.models import AuditLog
from apps.directory.models import Department, DoctorProfile
from apps.patients.models import PatientProfile
from apps.payments.models import Payment, Refund
from apps.payments.services import create_desk_payment, issue_refund, mark_desk_payment_received
from apps.reports.services import build_report
from apps.scheduling.models import Slot
from freezegun import freeze_time


@pytest.mark.django_db
def test_report_formulas_and_audit_immutability(client):
    dept = Department.objects.create(name="Cardiology")
    d_user = User.objects.create_user(email="d_rep@example.com", password="Password123!", role=User.Role.DOCTOR, full_name="Dr. Meera", mobile="+91 98450 90001")
    doc = DoctorProfile.objects.create(user=d_user, department=dept, speciality="Cardiology", qualification="MD", experience_years=14, consultation_fee=900, room="204", slot_minutes=30)
    adm = User.objects.create_user(email="adm_rep@example.com", password="Password123!", role=User.Role.ADMIN, full_name="Divya", mobile="+91 98450 90002")

    p1 = PatientProfile.objects.create(patient_code="P-0401", full_name="P1", mobile="+91 98450 90003")
    p2 = PatientProfile.objects.create(patient_code="P-0402", full_name="P2", mobile="+91 98450 90004")
    p3 = PatientProfile.objects.create(patient_code="P-0403", full_name="P3", mobile="+91 98450 90005")
    p4 = PatientProfile.objects.create(patient_code="P-0404", full_name="P4", mobile="+91 98450 90006")

    s1 = Slot.objects.create(doctor=doc, date=date(2026, 11, 24), start_time=time(9, 0), end_time=time(9, 30), status=Slot.Status.OPEN)
    s2 = Slot.objects.create(doctor=doc, date=date(2026, 11, 24), start_time=time(9, 30), end_time=time(10, 0), status=Slot.Status.OPEN)
    s3 = Slot.objects.create(doctor=doc, date=date(2026, 11, 24), start_time=time(10, 0), end_time=time(10, 30), status=Slot.Status.OPEN)
    s4 = Slot.objects.create(doctor=doc, date=date(2026, 11, 24), start_time=time(10, 30), end_time=time(11, 0), status=Slot.Status.OPEN)

    with freeze_time("2026-11-24 12:00:00+05:30"):
        a1 = confirm_booking(s1.id, p1, {"reason": "R1"}, booked_by=adm)
        a2 = confirm_booking(s2.id, p2, {"reason": "R2"}, booked_by=adm)
        a3 = confirm_booking(s3.id, p3, {"reason": "R3"}, booked_by=adm)
        a4 = confirm_booking(s4.id, p4, {"reason": "R4"}, booked_by=adm)

        pay1 = create_desk_payment(a1)
        mark_desk_payment_received(pay1, adm)
        pay1.refresh_from_db()
        assert pay1.status == Payment.Status.PAID

        mark_outcome(a1, Appointment.Status.COMPLETED, adm)
        mark_outcome(a2, Appointment.Status.COMPLETED, adm)
        mark_outcome(a3, Appointment.Status.NO_SHOW, adm)
        cancel_appointment(a4, adm, reason="Patient called")

        rep = build_report(date(2026, 11, 24), date(2026, 11, 24))
        assert rep["total"] == 4
        assert rep["completed"] == 2
        assert rep["cancelled"] == 1
        assert rep["no_show"] == 1
        assert rep["cancellation_rate"] == 25.0  # 1 / 4
        assert rep["no_show_rate"] == 33.3       # 1 / (2 + 1)
        assert rep["slot_use"] == 75.0           # 3 booked / 4 bookable

        # Append-only guard
        log = AuditLog.objects.first()
        with pytest.raises(PermissionDenied):
            log.remarks = "Tamper"
            log.save()
        with pytest.raises(PermissionDenied):
            log.delete()

        hist = AppointmentHistory.objects.first()
        with pytest.raises(PermissionDenied):
            hist.delete()

        # Admin screens & CSV exports
        client.force_login(adm)
        assert client.get("/admin/").status_code == 200
        assert client.get("/admin/reports/").status_code == 200
        assert client.get("/admin/reports/?export=csv").status_code == 200
        assert client.get("/admin/payments/").status_code == 200
        assert client.get("/admin/payments/?export=csv").status_code == 200
        assert client.get("/admin/audit/").status_code == 200

        # Management commands run cleanly
        call_command("release_holds")
        call_command("send_reminders")
