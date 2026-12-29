import pytest
from apps.accounts.models import User
from apps.directory.models import Clinic, Department, DoctorProfile
from apps.scheduling.models import Slot


@pytest.mark.django_db
def test_clinic_and_doctor_self_registration_and_isolation(client):
    dept = Department.objects.create(name="Cardiology")

    # 1. Clinic registers itself
    resp = client.post("/register/clinic/", {
        "clinic_name": "Palakkad Heart Care",
        "city": "Palakkad",
        "address": "Stadium Bypass Road, Palakkad",
        "clinic_phone": "0491 255 1111",
        "hours_summary": "Mon-Sat 9:00 to 18:00",
        "admin_name": "Ramesh Menon",
        "email": "ramesh@heartcare.example",
        "mobile": "9845011199",
        "password": "ClinicPassword123!",
        "confirm_password": "ClinicPassword123!",
    })
    assert resp.status_code == 302
    assert resp["Location"] == "/admin/"
    clinic_a = Clinic.objects.get(name="Palakkad Heart Care")
    client.post("/sign-out/")

    # 2. Another clinic registers itself
    clinic_b_owner = User.objects.create_user(
        email="ownerb@clinicb.example", password="Password123!", role=User.Role.ADMIN,
        full_name="Owner B", mobile="+91 98450 22299",
    )
    clinic_b = Clinic.objects.create(name="Clinic B", city="Palakkad", address="Chittur Road", owner=clinic_b_owner)
    doc_b_user = User.objects.create_user(
        email="docb@clinicb.example", password="Password123!", role=User.Role.DOCTOR,
        full_name="Dr. B", mobile="+91 98450 33399",
    )
    DoctorProfile.objects.create(
        user=doc_b_user, department=dept, clinic=clinic_b, speciality="Cardio",
        qualification="MD", experience_years=10, consultation_fee=800, room="Clinic B", slot_minutes=30,
    )

    # 3. Independent doctor registers at Clinic A
    resp_doc = client.post("/register/doctor/", {
        "full_name": "Dr. Priya Nair",
        "email": "priya@heartcare.example",
        "mobile": "9845044499",
        "department": dept.id,
        "clinic": clinic_a.id,
        "speciality": "Cardiology",
        "qualification": "MD, DM",
        "experience_years": 8,
        "consultation_fee": 850,
        "slot_minutes": 30,
        "password": "DocPassword123!",
        "confirm_password": "DocPassword123!",
    })
    assert resp_doc.status_code == 302
    assert resp_doc["Location"] == "/doctor/today/"
    doc_a = DoctorProfile.objects.get(user__email="priya@heartcare.example")
    assert doc_a.clinic == clinic_a
    assert Slot.objects.filter(doctor=doc_a).count() > 0

    # 4. Clinic A admin sees Dr. Priya Nair, NOT Dr. B
    client.force_login(clinic_a.owner)
    doctors_page = client.get("/admin/doctors/")
    assert doctors_page.status_code == 200
    assert b"Dr. Priya Nair" in doctors_page.content
    assert b"Dr. B" not in doctors_page.content
