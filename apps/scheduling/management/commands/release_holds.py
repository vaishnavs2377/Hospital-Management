from django.core.management.base import BaseCommand
from apps.scheduling.services import release_expired_holds


class Command(BaseCommand):
    help = "Release expired 5-minute payment holds back to open."

    def handle(self, *args, **options):
        released = release_expired_holds()
        self.stdout.write(self.style.SUCCESS(f"Released {released} expired hold(s)."))
