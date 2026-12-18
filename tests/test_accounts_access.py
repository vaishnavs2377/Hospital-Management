from datetime import date, timedelta
import pytest
from django.core import mail
from django.utils import timezone
from freezegun import freeze_time

from apps.accounts.models import User
from apps.patients.models import PatientProfile


@pytest.mark.django_db
def test_role_access_matrix(client):
    patient = User.objects.create_user(
        email="pat@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Kavya Nair", mobile="+91 98450 11111",
    )
    doctor = User.objects.create_user(
        email="doc@example.com", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. Meera", mobile="+91 98450 22222",
    )
    admin = User.objects.create_user(
        email="adm@example.com", password="Password123!", role=User.Role.ADMIN,
        full_name="Divya Shetty", mobile="+91 98450 33333",
    )

    # Unauthenticated redirects to /sign-in/
    for url in ("/dashboard/", "/doctor/today/", "/admin/"):
        resp = client.get(url)
        assert resp.status_code == 302
        assert "/sign-in/" in resp["Location"]

    # Patient
    client.force_login(patient)
    assert client.get("/dashboard/").status_code == 200
    assert client.get("/doctor/today/").status_code == 403
    assert client.get("/admin/").status_code == 403

    # Doctor
    client.force_login(doctor)
    assert client.get("/doctor/today/").status_code == 200
    assert client.get("/dashboard/").status_code == 403
    assert client.get("/admin/").status_code == 403

    # Admin
    client.force_login(admin)
    assert client.get("/admin/").status_code == 200
    assert client.get("/dashboard/").status_code == 403
    assert client.get("/doctor/today/").status_code == 403


@pytest.mark.django_db
def test_registration_and_walk_in_dob_linking(client):
    walk_in = PatientProfile.objects.create(
        patient_code="P-0001",
        full_name="Suresh Kulkarni",
        mobile="+91 98450 11222",
        date_of_birth=date(1974, 5, 10),
        walk_in=True,
    )

    # Wrong DOB should block linking
    resp_bad = client.post("/register/", {
        "full_name": "Suresh Kulkarni",
        "date_of_birth": "1980-01-01",
        "gender": "Male",
        "mobile": "9845011222",
        "email": "suresh@example.com",
        "password": "StrongPassword123!",
        "confirm_password": "StrongPassword123!",
        "terms_accepted": "on",
    })
    assert resp_bad.status_code == 400
    assert PatientProfile.objects.get(pk=walk_in.pk).user is None

    # Matching DOB links existing walk-in profile
    resp_ok = client.post("/register/", {
        "full_name": "Suresh Kulkarni",
        "date_of_birth": "1974-05-10",
        "gender": "Male",
        "mobile": "9845011222",
        "email": "suresh@example.com",
        "password": "StrongPassword123!",
        "confirm_password": "StrongPassword123!",
        "terms_accepted": "on",
    })
    assert resp_ok.status_code == 302
    assert resp_ok["Location"] == "/dashboard/"
    walk_in.refresh_from_db()
    assert walk_in.user is not None
    assert walk_in.walk_in is False


@pytest.mark.django_db
def test_remember_email_and_inactivity_timeout(client):
    User.objects.create_user(
        email="kavya@example.com", password="Password123!", role=User.Role.PATIENT,
        full_name="Kavya Nair", mobile="+91 98450 12345",
    )
    with freeze_time("2026-11-24 10:00:00+05:30") as frozen:
        resp = client.post("/sign-in/", {
            "email": "kavya@example.com",
            "password": "Password123!",
            "remember_email": "on",
        })
        assert resp.status_code == 302
        assert client.cookies["halcyon_remember_email"].value == "kavya@example.com"
        assert client.get("/dashboard/").status_code == 200

        # Advance 21 minutes -> session expires
        frozen.tick(delta=timedelta(minutes=21))
        expired_resp = client.get("/dashboard/")
        assert expired_resp.status_code == 302
        assert expired_resp["Location"] == "/session-expired/"


@pytest.mark.django_db
def test_password_reset_single_use_and_30_min_expiry(client):
    user = User.objects.create_user(
        email="reset@example.com", password="OldPassword123!", role=User.Role.PATIENT,
        full_name="Reset User", mobile="+91 98450 99999",
    )
    with freeze_time("2026-11-24 10:00:00+05:30") as frozen:
        client.post("/reset/", {"email": "reset@example.com"})
        assert len(mail.outbox) == 1
        body = mail.outbox[0].body
        reset_path = "/" + body.split("http://testserver/")[1].strip()

        # Valid before 30 min
        assert client.get(reset_path).status_code == 200
        resp = client.post(reset_path, {
            "new_password": "NewStrongPassword456!",
            "confirm_password": "NewStrongPassword456!",
        })
        assert resp.status_code == 302

        # Single-use: reusing link redirects to expired
        reuse = client.get(reset_path)
        assert reuse.status_code == 302
        assert reuse["Location"] == "/reset/expired/"

        # New token expires after 31 minutes
        client.post("/reset/", {"email": "reset@example.com"})
        reset_path_2 = "/" + mail.outbox[1].body.split("http://testserver/")[1].strip()
        frozen.tick(delta=timedelta(minutes=31))
        expired = client.get(reset_path_2)
        assert expired.status_code == 302
        assert expired["Location"] == "/reset/expired/"
