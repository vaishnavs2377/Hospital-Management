import pytest
from django.core.cache import cache

from apps.accounts.models import User
from apps.directory.models import Department, DoctorProfile
from apps.patients.models import PatientProfile


@pytest.mark.django_db
def test_full_permission_matrix_and_security_headers(client):
    dept = Department.objects.create(name="Cardiology")
    pat_u = User.objects.create_user(email="pm@example.com", password="Password123!", role=User.Role.PATIENT, full_name="Pat", mobile="+91 98450 91001")
    PatientProfile.objects.create(user=pat_u, patient_code="P-0901", full_name="Pat", mobile="+91 98450 91001")
    doc_u = User.objects.create_user(email="dm@example.com", password="Password123!", role=User.Role.DOCTOR, full_name="Dr. M", mobile="+91 98450 91002")
    DoctorProfile.objects.create(user=doc_u, department=dept, speciality="Cardio", qualification="MD", experience_years=10, consultation_fee=900, room="204", slot_minutes=30)
    adm_u = User.objects.create_user(email="am@example.com", password="Password123!", role=User.Role.ADMIN, full_name="Adm", mobile="+91 98450 91003")

    patient_urls = ["/dashboard/", "/appointments/", "/profile/"]
    doctor_urls = ["/doctor/today/", "/doctor/appointments/", "/doctor/schedule/", "/doctor/profile/"]
    admin_urls = [
        "/admin/", "/admin/appointments/", "/admin/book/", "/admin/patients/",
        "/admin/doctors/", "/admin/departments/", "/admin/schedule/",
        "/admin/payments/", "/admin/reports/", "/admin/audit/",
    ]

    # Public & 404
    assert client.get("/").status_code == 200
    assert client.get("/find-us/").status_code == 200
    assert client.get("/style-guide/").status_code == 200
    assert client.get("/non-existent-page-404/").status_code == 404

    client.force_login(pat_u)
    for u in patient_urls:
        r = client.get(u)
        assert r.status_code == 200
        assert r["X-Content-Type-Options"] == "nosniff"
        assert r["Cache-Control"] == "no-store"
    for u in doctor_urls + admin_urls:
        assert client.get(u).status_code == 403

    client.force_login(doc_u)
    for u in doctor_urls:
        assert client.get(u).status_code == 200
    for u in patient_urls + admin_urls:
        assert client.get(u).status_code == 403

    client.force_login(adm_u)
    for u in admin_urls:
        assert client.get(u).status_code == 200
    for u in patient_urls + doctor_urls:
        assert client.get(u).status_code == 403


@pytest.mark.django_db
def test_sign_in_rate_limit(client):
    cache.clear()
    for i in range(10):
        resp = client.post("/sign-in/", {"email": "nobody@example.com", "password": "wrong"})
        assert resp.status_code == 400
    limited = client.post("/sign-in/", {"email": "nobody@example.com", "password": "wrong"})
    assert limited.status_code == 429
