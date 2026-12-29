from datetime import timedelta
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.directory.models import Clinic, DoctorProfile


class WorkingHours(models.Model):
    WEEKDAYS = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="working_hours")
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAYS)
    start = models.TimeField()
    end = models.TimeField()

    class Meta:
        ordering = ["doctor", "weekday"]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "weekday"], name="uniq_working_hours_doctor_weekday"),
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="working_hours_end_gt_start"),
            models.CheckConstraint(condition=Q(weekday__gte=0, weekday__lte=6), name="working_hours_valid_weekday"),
        ]

    def __str__(self):
        return f"{self.doctor.full_name} — {self.get_weekday_display()} {self.start:%H:%M}-{self.end:%H:%M}"


class Leave(models.Model):
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="leaves")
    from_date = models.DateField()
    to_date = models.DateField()
    full_day = models.BooleanField(default=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-from_date"]
        indexes = [models.Index(fields=["doctor", "from_date", "to_date"])]
        constraints = [
            models.CheckConstraint(condition=Q(to_date__gte=F("from_date")), name="leave_to_gte_from"),
        ]

    def __str__(self):
        return f"{self.doctor.full_name} leave {self.from_date} to {self.to_date}"


class Holiday(models.Model):
    clinic = models.ForeignKey(Clinic, on_delete=models.CASCADE, null=True, blank=True, related_name="holidays")
    date = models.DateField()
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(fields=["clinic", "date"], name="uniq_holiday_clinic_date"),
        ]

    def __str__(self):
        return f"{self.date} — {self.name}"


class SlotQuerySet(models.QuerySet):
    def bookable(self, include_within_hour=False):
        now = timezone.localtime(timezone.now())
        today = now.date()
        max_date = today + timedelta(days=getattr(settings, "BOOKING_WINDOW_DAYS", 30))
        qs = self.filter(
            doctor__is_active=True,
            doctor__department__is_active=True,
            doctor__department__show_for_booking=True,
            date__gte=today,
            date__lte=max_date,
        ).filter(
            Q(status=Slot.Status.OPEN) | Q(status=Slot.Status.HELD, held_until__lt=now)
        )
        if not include_within_hour:
            cutoff_dt = now + timedelta(hours=getattr(settings, "ONLINE_BOOKING_CUTOFF_HOURS", 1))
            qs = qs.filter(
                Q(date__gt=cutoff_dt.date()) | Q(date=cutoff_dt.date(), start_time__gte=cutoff_dt.time())
            )
        else:
            qs = qs.filter(Q(date__gt=today) | Q(date=today, start_time__gte=now.time()))
        return qs


class Slot(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        BOOKED = "booked", "Booked"
        HELD = "held", "Held"
        BLOCKED = "blocked", "Blocked"
        LEAVE = "leave", "Leave"

    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="slots")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    held_until = models.DateTimeField(null=True, blank=True, db_index=True)
    held_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="held_slots",
    )

    objects = SlotQuerySet.as_manager()

    class Meta:
        ordering = ["date", "start_time"]
        indexes = [models.Index(fields=["doctor", "date", "status"])]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "date", "start_time"], name="uniq_slot_doctor_date_time"),
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="slot_end_gt_start"),
        ]

    def __str__(self):
        return f"{self.doctor.full_name} {self.date} {self.start_time:%H:%M} ({self.status})"
