from django.utils import timezone


def halcyon_context(request):
    user = getattr(request, "user", None)
    role = user.role if (user and user.is_authenticated) else "public"
    return {
        "current_role": role,
        "today_ist": timezone.localdate(),
        "clinic": {
            "name": "Halcyon Clinic",
            "address": "Stadium Bypass Road, near Indira Gandhi Municipal Stadium, Palayapettai, Palakkad 678001",
            "phone": "0491 254 4567",
            "hours": "Mon–Fri 8:00 to 18:00, Sat 9:00 to 13:00",
        },
    }
