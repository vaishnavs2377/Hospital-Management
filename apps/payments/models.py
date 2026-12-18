from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.patients.models import PatientProfile
from apps.scheduling.models import Slot


class Payment(models.Model):
    class Method(models.TextChoices):
        UPI = "upi", "UPI"
        CARD = "card", "Card"
        NETBANKING = "netbanking", "Net banking"
        WALLET = "wallet", "Wallet"
        DESK = "desk", "Pay at desk"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        PAY_AT_DESK = "pay_at_desk", "Pay at desk"
        REFUND_DUE = "refund_due", "Refund due"
        REFUNDED = "refunded", "Refunded"

    appointment = models.ForeignKey(
        Appointment, on_delete=models.PROTECT, null=True, blank=True, related_name="payments"
    )
    patient = models.ForeignKey(PatientProfile, on_delete=models.PROTECT, related_name="payments")
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name="payments")
    amount = models.PositiveIntegerField()
    consultation_fee = models.PositiveIntegerField()
    booking_fee = models.PositiveIntegerField(default=0)
    method = models.CharField(max_length=20, choices=Method.choices, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    gateway_order_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    gateway_payment_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    gateway_reference = models.CharField(max_length=100, blank=True, default="")
    draft_details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount=F("consultation_fee") + F("booking_fee")),
                name="payment_amount_equals_fees",
            ),
        ]

    def __str__(self):
        return f"Payment #{self.id} ₹{self.amount} ({self.status})"


class Refund(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSED = "processed", "Processed"

    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="refund")
    amount = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reason = models.CharField(max_length=255, blank=True, default="")
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    processed_at = models.DateTimeField(null=True, blank=True)
    gateway_refund_id = models.CharField(max_length=100, unique=True, null=True, blank=True)

    def __str__(self):
        return f"Refund ₹{self.amount} ({self.status})"
