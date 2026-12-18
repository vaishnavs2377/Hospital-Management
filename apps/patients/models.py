from django.conf import settings
from django.db import models, transaction
from django.utils import timezone


class PatientProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="patient_profile",
    )
    patient_code = models.CharField(max_length=12, unique=True, db_index=True)
    full_name = models.CharField(max_length=150, db_index=True)
    mobile = models.CharField(max_length=15, unique=True, db_index=True)
    email = models.EmailField(max_length=254, null=True, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    age_years = models.PositiveSmallIntegerField(null=True, blank=True)
    gender = models.CharField(max_length=16, blank=True, default="")
    address = models.TextField(blank=True, default="")
    walk_in = models.BooleanField(default=False, db_index=True)
    emergency_contact_name = models.CharField(max_length=150, blank=True, default="")
    emergency_contact_phone = models.CharField(max_length=15, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.patient_code} — {self.full_name}"

    @classmethod
    def generate_next_code(cls):
        with transaction.atomic():
            last = cls.objects.select_for_update().order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            return f"P-{next_num:04d}"

    @classmethod
    def get_or_create_for_user(cls, user):
        profile = cls.objects.filter(user=user).first()
        if profile:
            return profile
        return cls.objects.create(
            user=user,
            patient_code=cls.generate_next_code(),
            full_name=user.full_name,
            mobile=user.mobile,
            email=user.email,
            date_of_birth=user.date_of_birth,
            gender=user.gender,
            address=user.address,
            walk_in=False,
        )
