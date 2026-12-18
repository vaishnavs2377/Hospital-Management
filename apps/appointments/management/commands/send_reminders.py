from datetime import timedelta
from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.mail import send_mail
from django.utils import timezone

from apps.appointments.models import Appointment


class Command(BaseCommand):
    help = "Send optional email reminders for tomorrow's confirmed appointments."

    def handle(self, *args, **options):
        tomorrow = timezone.localdate() + timedelta(days=1)
        appts = Appointment.objects.filter(
            status=Appointment.Status.CONFIRMED, slot__date=tomorrow
        ).select_related("patient", "doctor__user", "slot")
        sent = 0
        for a in appts:
            recipient = a.contact_email or a.patient.email
            if recipient:
                send_mail(
                    subject=f"Reminder: Halcyon appointment tomorrow ({a.reference})",
                    message=(
                        f"Reminder for {a.patient.full_name}: your appointment with {a.doctor.full_name} "
                        f"is tomorrow ({a.slot.date}) at {a.slot.start_time:%H:%M} in {a.doctor.room}."
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[recipient],
                )
                sent += 1
        self.stdout.write(self.style.SUCCESS(f"Sent {sent} reminder email(s)."))
