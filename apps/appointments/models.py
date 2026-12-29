from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.directory.models import DoctorProfile
from apps.patients.models import PatientProfile
from apps.scheduling.models import Slot


class AppointmentQuerySet(models.QuerySet):
    def upcoming(self):
        now = timezone.localtime(timezone.now())
        return self.filter(status=Appointment.Status.CONFIRMED).filter(
            Q(slot__date__gt=now.date())
            | Q(slot__date=now.date(), slot__start_time__gte=now.time())
        )


class Appointment(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "Confirmed", "Confirmed"
        COMPLETED = "Completed", "Completed"
        CANCELLED = "Cancelled", "Cancelled"
        NO_SHOW = "No-show", "No-show"
        PENDING = "Pending", "Pending"

    class BookedVia(models.TextChoices):
        ONLINE = "online", "Online"
        DESK = "desk", "Desk"

    reference = models.CharField(max_length=24, unique=True, db_index=True)
    patient = models.ForeignKey(PatientProfile, on_delete=models.PROTECT, related_name="appointments")
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="appointments")
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name="appointments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CONFIRMED, db_index=True)
    visit_type = models.CharField(max_length=40, default="First consultation")
    reason = models.CharField(max_length=300, blank=True, default="")
    contact_mobile = models.CharField(max_length=15)
    contact_email = models.EmailField(max_length=254, blank=True, default="")
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="booked_appointments")
    booked_via = models.CharField(max_length=10, choices=BookedVia.choices, default=BookedVia.ONLINE, db_index=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    cancelled_reason = models.CharField(max_length=255, blank=True, default="")
    doctor_notes = models.TextField(blank=True, default="")

    objects = AppointmentQuerySet.as_manager()

    class Meta:
        ordering = ["-slot__date", "-slot__start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["slot"],
                condition=Q(status__in=["Confirmed", "Completed", "No-show"]),
                name="uniq_active_appointment_per_slot",
            ),
        ]

    def __str__(self):
        return f"{self.reference} ({self.status})"


class AppointmentHistory(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="history")
    from_status = models.CharField(max_length=16, blank=True, default="")
    to_status = models.CharField(max_length=16, db_index=True)
    from_slot = models.ForeignKey(Slot, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    to_slot = models.ForeignKey(Slot, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    actor_role = models.CharField(max_length=16, default="system")
    remark = models.CharField(max_length=300, blank=True, default="")
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["timestamp"]
        indexes = [models.Index(fields=["appointment", "timestamp"])]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionDenied("AppointmentHistory is append-only and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("AppointmentHistory is append-only and cannot be deleted.")

    def __str__(self):
        return f"{self.appointment.reference}: {self.from_status or 'New'} -> {self.to_status}"
