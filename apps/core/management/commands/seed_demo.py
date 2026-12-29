from datetime import date, time
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User
from apps.directory.models import Clinic, Department, DoctorProfile
from apps.patients.models import PatientProfile
from apps.scheduling.models import Holiday, WorkingHours
from apps.scheduling.services import generate_slots


class Command(BaseCommand):
    help = "Seed Halcyon demo data (6 active + 1 inactive dept, 7 doctors, patients, holidays, 30d slots)."

    @transaction.atomic
    def handle(self, *args, **options):
        depts_data = [
            ("Cardiology", "Heart and circulation. Consultations, ECG and follow-up.", True, "Main Wing", "Second floor"),
            ("General medicine", "First point of care for adults.", True, "Main Wing", "Second floor"),
            ("Dermatology", "Skin, hair and nails.", True, "East Wing", "First floor"),
            ("Paediatrics", "Children up to 16 years.", True, "East Wing", "First floor"),
            ("ENT", "Ear, nose and throat.", True, "West Wing", "Third floor"),
            ("Orthopaedics", "Bones and joints.", True, "West Wing", "Third floor"),
            ("Gynaecology", "Not yet open for booking.", False, "East Wing", "First floor"),
        ]
        depts = {}
        for name, desc, active, block, floor in depts_data:
            dept, _ = Department.objects.get_or_create(
                name=name,
                defaults={
                    "description": desc,
                    "is_active": active,
                    "show_for_booking": active,
                    "building_block": block,
                    "floor": floor,
                },
            )
            depts[name] = dept

        clinics_data = [
            ("KIMS Avitis Hospital", "Palakkad", "Nemmara / Stadium Bypass Road, Palakkad 678001", "0491 254 4567", 10.7750, 76.6510),
            ("Lakshmi Hospital", "Palakkad", "Chittur Road, Palakkad 678013", "086060 48999", 10.7685, 76.6578),
            ("Thangam Hospital (PMRC)", "Palakkad", "West Yakkara, Civil Station Road, Palakkad 678001", "0491 251 5717", 10.7658, 76.6535),
            ("Ascent ENT Hospital", "Palakkad", "Robinson Road, Sultanpet, Palakkad 678001", "0491 252 3400", 10.7742, 76.6502),
        ]
        clinics = {}
        for c_name, c_city, c_addr, c_phone, c_lat, c_lng in clinics_data:
            cl, _ = Clinic.objects.update_or_create(
                name=c_name,
                defaults={
                    "city": c_city,
                    "address": c_addr,
                    "phone": c_phone,
                    "latitude": c_lat,
                    "longitude": c_lng,
                    "is_active": True,
                },
            )
            clinics[c_name] = cl

        # Platform Super-Admin user
        User.objects.get_or_create(
            email="divya@halcyon.example",
            defaults={
                "role": User.Role.ADMIN,
                "full_name": "Divya Shetty",
                "mobile": "+91 98450 00001",
                "is_staff": True,
                "is_superuser": True,
            },
        )
        admin_user = User.objects.get(email="divya@halcyon.example")
        admin_user.role = User.Role.ADMIN
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.is_active = True
        admin_user.set_password("HalcyonAdmin123!")
        admin_user.save(update_fields=["role", "is_staff", "is_superuser", "is_active", "password"])

        doctors_data = [
            ("Dr. Sundeep K.B", "sundeep@halcyon.example", "+91 98450 10001", "Cardiology", "KIMS Avitis Hospital", "Interventional Cardiology", "MRCP (UK), DNB (Cardiology)", 14, 900, "KIMS Avitis Hospital, Stadium Bypass Road, Palakkad", 30, True, [0, 1, 2, 3, 4], time(9, 0), time(13, 0)),
            ("Dr. Bharat Gopal", "bharat@halcyon.example", "+91 98450 10002", "General medicine", "Lakshmi Hospital", "Internal Medicine", "MBBS, MD (General Medicine)", 12, 600, "Lakshmi Hospital, Chittur Road, Palakkad", 30, True, [0, 1, 2, 3, 4, 5], time(9, 0), time(13, 0)),
            ("Dr. P. S. Aneesh", "aneesh@halcyon.example", "+91 98450 10003", "Dermatology", "Thangam Hospital (PMRC)", "Clinical Dermatology", "MBBS, MD (Dermatology)", 11, 800, "Thangam Hospital, Civil Station Road, Palakkad", 30, True, [1, 2, 3, 4, 5], time(10, 0), time(14, 0)),
            ("Dr. Naveen Sivadas", "naveen@halcyon.example", "+91 98450 10004", "Paediatrics", "Lakshmi Hospital", "Paediatrics & Child Health", "MBBS, MD (Paediatrics)", 15, 700, "Lakshmi Hospital, Chittur Road, Palakkad", 30, True, [0, 1, 2, 3, 4], time(9, 0), time(13, 0)),
            ("Dr. Sankar Viswanath", "sankar@halcyon.example", "+91 98450 10005", "ENT", "Ascent ENT Hospital", "ENT, Head & Neck Surgery", "MBBS, MS (ENT)", 16, 700, "Ascent ENT Hospital, Robinson Road, Palakkad", 30, True, [1, 2, 3, 4], time(9, 0), time(13, 0)),
            ("Dr. Nithin M", "nithin@halcyon.example", "+91 98450 10006", "Orthopaedics", "KIMS Avitis Hospital", "Trauma & Joint Replacement", "MBBS, MS (Orthopaedics)", 10, 800, "KIMS Avitis Hospital, Stadium Bypass Road, Palakkad", 30, True, [2, 3, 4, 5], time(9, 0), time(13, 0)),
            ("Dr. Usha Vijayapadman", "usha@halcyon.example", "+91 98450 10007", "Dermatology", "Thangam Hospital (PMRC)", "Medical Cosmetology", "MBBS, DDVL", 20, 800, "Dermatology Wing, Palakkad", 30, False, [], time(9, 0), time(13, 0)),
        ]
        for full_name, email, mobile, dept_name, clinic_name, spec, qual, exp, fee, room, mins, active, weekdays, st, et in doctors_data:
            user, created = User.objects.update_or_create(
                mobile=mobile,
                defaults={
                    "email": email,
                    "role": User.Role.DOCTOR,
                    "full_name": full_name,
                    "is_active": active,
                },
            )
            if created or not user.has_usable_password():
                user.set_password("HalcyonDoc123!")
                user.save(update_fields=["password"])
            doc, _ = DoctorProfile.objects.update_or_create(
                user=user,
                defaults={
                    "department": depts[dept_name],
                    "clinic": clinics[clinic_name],
                    "speciality": spec,
                    "qualification": qual,
                    "experience_years": exp,
                    "consultation_fee": fee,
                    "room": room,
                    "slot_minutes": mins,
                    "is_active": active,
                },
            )
            for wd in weekdays:
                WorkingHours.objects.get_or_create(
                    doctor=doc, weekday=wd, defaults={"start": st, "end": et}
                )

        # Sample online patient & walk-in patient
        p_user, created = User.objects.get_or_create(
            email="kavya.nair@example.com",
            defaults={
                "role": User.Role.PATIENT,
                "full_name": "Kavya Nair",
                "mobile": "+91 98450 12345",
                "date_of_birth": date(1994, 3, 12),
                "gender": "Female",
                "address": "14, Stadium Bypass Road, Palakkad",
            },
        )
        if created:
            p_user.set_password("HalcyonPat123!")
            p_user.save(update_fields=["password"])
        PatientProfile.objects.get_or_create(
            mobile="+91 98450 12345",
            defaults={
                "user": p_user,
                "patient_code": "P-0142",
                "full_name": "Kavya Nair",
                "email": "kavya.nair@example.com",
                "date_of_birth": date(1994, 3, 12),
                "gender": "Female",
                "address": "14, Stadium Bypass Road, Palakkad",
                "walk_in": False,
                "emergency_contact_name": "Ramesh Nair",
                "emergency_contact_phone": "+91 98450 54321",
            },
        )
        PatientProfile.objects.get_or_create(
            mobile="+91 98450 11222",
            defaults={
                "user": None,
                "patient_code": "P-0198",
                "full_name": "Suresh Kulkarni",
                "age_years": 52,
                "gender": "Male",
                "walk_in": True,
            },
        )

        # Holidays
        Holiday.objects.get_or_create(date=date(2026, 12, 25), defaults={"name": "Christmas Day"})
        Holiday.objects.get_or_create(date=date(2027, 1, 1), defaults={"name": "New Year's Day"})

        created_slots = generate_slots()
        self.stdout.write(self.style.SUCCESS(f"Demo data seeded. Generated {created_slots} slots."))
