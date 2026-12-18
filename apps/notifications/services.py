from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string


def send_booking_confirmation(appointment):
    recipient = appointment.contact_email or appointment.patient.email
    if not recipient:
        return
    ctx = {"appointment": appointment}
    body = render_to_string("emails/booking_confirmed.txt", ctx)
    send_mail(
        subject=f"Appointment confirmed — {appointment.reference}",
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
    )


def send_cancellation_email(appointment, refund_amount=0):
    recipient = appointment.contact_email or appointment.patient.email
    if not recipient:
        return
    ctx = {"appointment": appointment, "refund_amount": refund_amount}
    body = render_to_string("emails/booking_cancelled.txt", ctx)
    send_mail(
        subject=f"Appointment cancelled — {appointment.reference}",
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
    )


def send_reschedule_email(appointment, old_slot, new_slot, reason):
    recipient = appointment.contact_email or appointment.patient.email
    if not recipient:
        return
    ctx = {"appointment": appointment, "old_slot": old_slot, "new_slot": new_slot, "reason": reason}
    body = render_to_string("emails/booking_rescheduled.txt", ctx)
    send_mail(
        subject=f"Appointment rescheduled — {appointment.reference}",
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
    )
