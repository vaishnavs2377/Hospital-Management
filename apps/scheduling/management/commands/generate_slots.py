from django.core.management.base import BaseCommand
from apps.scheduling.services import generate_slots


class Command(BaseCommand):
    help = "Generate rolling 30-day slots for all active doctors (idempotent)."

    def handle(self, *args, **options):
        created = generate_slots()
        self.stdout.write(self.style.SUCCESS(f"Generated {created} new slot(s)."))
