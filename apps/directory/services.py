from django.db import transaction


@transaction.atomic
def deactivate_doctor(doctor, actor=None):
    doctor.is_active = False
    doctor.save(update_fields=["is_active"])
    return doctor


@transaction.atomic
def activate_doctor(doctor, actor=None):
    doctor.is_active = True
    doctor.save(update_fields=["is_active"])
    return doctor


@transaction.atomic
def deactivate_department(department, actor=None):
    department.is_active = False
    department.show_for_booking = False
    department.save(update_fields=["is_active", "show_for_booking"])
    return department
