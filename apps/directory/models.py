from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify


class Clinic(models.Model):
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    city = models.CharField(max_length=80, default="Palakkad", db_index=True)
    address = models.CharField(max_length=255)
    phone = models.CharField(max_length=20, blank=True, default="")
    latitude = models.FloatField(default=10.7750)
    longitude = models.FloatField(default=76.6510)
    hours_summary = models.CharField(max_length=120, default="Mon–Sat 9:00 to 18:00")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_clinics",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "clinic"
            slug = base
            idx = 1
            while Clinic.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                idx += 1
                slug = f"{base}-{idx}"
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.city})"


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    show_for_booking = models.BooleanField(default=True, db_index=True)
    building_block = models.CharField(max_length=50, default="Block B")
    floor = models.CharField(max_length=50, blank=True, default="")

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DoctorProfile(models.Model):
    SLOT_DURATION_CHOICES = [(15, "15 min"), (30, "30 min")]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="doctor_profile",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="doctors",
    )
    clinic = models.ForeignKey(
        Clinic,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="doctors",
    )
    slug = models.SlugField(max_length=120, unique=True)
    speciality = models.CharField(max_length=120)
    qualification = models.CharField(max_length=150)
    experience_years = models.PositiveSmallIntegerField(default=0)
    consultation_fee = models.PositiveIntegerField(help_text="Integer rupees (INR)")
    room = models.CharField(max_length=100)
    slot_minutes = models.PositiveSmallIntegerField(choices=SLOT_DURATION_CHOICES, default=30)
    is_active = models.BooleanField(default=True, db_index=True)
    bio = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["user__full_name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(slot_minutes__in=[15, 30]),
                name="doctor_valid_slot_minutes",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.user.full_name.replace("Dr.", "").strip())
            self.slug = base or f"doctor-{self.user_id}"
        super().save(*args, **kwargs)

    @property
    def full_name(self):
        return self.user.full_name

    def __str__(self):
        return f"{self.user.full_name} ({self.department.name})"
