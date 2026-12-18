from django.utils import timezone


def halcyon_context(request):
    user = getattr(request, "user", None)
    role = user.role if (user and user.is_authenticated) else "public"
    return {
        "current_role": role,
        "today_ist": timezone.localdate(),
        "clinic": {
            "name": "Halcyon Clinic",
            "address": "14 Lakeview Road, near Cedar Avenue Metro, Bengaluru 560001",
            "phone": "080 4123 4567",
            "hours": "Mon–Fri 8:00 to 18:00, Sat 9:00 to 13:00",
        },
    }
