from django.core.management.base import BaseCommand

from apps.appointments.services import mark_overdue_appointments_noshow


class Command(BaseCommand):
    help = "Mark overdue Confirmed appointments from past dates as No-show."

    def handle(self, *args, **options):
        count = mark_overdue_appointments_noshow()
        self.stdout.write(self.style.SUCCESS(f"Marked {count} overdue appointment(s) as No-show."))
