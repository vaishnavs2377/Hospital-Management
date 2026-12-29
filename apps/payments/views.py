import csv
import hashlib
import hmac
import json
import uuid
from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.accounts.mixins import AdminRequiredMixin, PatientRequiredMixin, get_user_clinic
from apps.appointments.models import Appointment
from apps.appointments.services import OverlapError, SlotUnavailableError, confirm_booking
from apps.scheduling.models import Slot
from apps.scheduling.services import get_open_slots
from .models import Payment
from .services import (
    GatewaySignatureError,
    create_desk_payment,
    create_payment_order,
    handle_gateway_webhook,
    issue_refund,
    mark_desk_payment_received,
)


class PaymentCheckoutView(PatientRequiredMixin, View):
    template_name = "payments/checkout.html"

    def get(self, request):
        pending = request.session.get("pending_booking")
        if not pending or not pending.get("slot_id"):
            return redirect("directory:doctor_list")
        slot = get_object_or_404(Slot.objects.select_related("doctor__user", "doctor__department"), pk=pending["slot_id"])
        booking_fee = getattr(settings, "BOOKING_FEE_INR", 30)
        return render(
            request,
            self.template_name,
            {
                "slot": slot,
                "consultation_fee": slot.doctor.consultation_fee,
                "booking_fee": booking_fee,
                "total_online": slot.doctor.consultation_fee + booking_fee,
            },
        )

    def post(self, request):
        pending = request.session.get("pending_booking")
        if not pending or not pending.get("slot_id"):
            return redirect("directory:doctor_list")
        slot = get_object_or_404(Slot.objects.select_related("doctor__user", "doctor__department"), pk=pending["slot_id"])
        patient = request.user.patient_profile
        method = request.POST.get("method", "upi")

        if method == "desk":
            try:
                appt = confirm_booking(
                    slot_id=slot.id,
                    patient=patient,
                    details=pending,
                    booked_by=request.user,
                    booked_via=Appointment.BookedVia.ONLINE,
                )
                create_desk_payment(appt)
                request.session.pop("pending_booking", None)
                return redirect("appointments:confirmation_slip", reference=appt.reference)
            except SlotUnavailableError:
                return render(
                    request,
                    "appointments/slot_taken.html",
                    {"slot": slot, "open_slots": get_open_slots(slot.doctor, slot.date)[:4]},
                    status=409,
                )
            except OverlapError as exc:
                messages.error(request, str(exc))
                return redirect("directory:doctor_detail", slug=slot.doctor.slug)

        try:
            payment = create_payment_order(slot.id, patient, pending, method, request.user)
            request.session["pending_payment_id"] = payment.id
            return redirect("payments:checkout_card")
        except SlotUnavailableError:
            return render(
                request,
                "appointments/slot_taken.html",
                {"slot": slot, "open_slots": get_open_slots(slot.doctor, slot.date)[:4]},
                status=409,
            )


class SimulatedCheckoutView(PatientRequiredMixin, View):
    template_name = "payments/checkout_card.html"

    def get(self, request):
        payment_id = request.session.get("pending_payment_id")
        if not payment_id:
            return redirect("directory:doctor_list")
        payment = get_object_or_404(
            Payment.objects.select_related("slot__doctor__user", "slot__doctor__department"),
            pk=payment_id,
            patient=request.user.patient_profile,
        )
        now = timezone.now()
        remaining_sec = 0
        if payment.slot.held_until and payment.slot.held_until > now:
            remaining_sec = int((payment.slot.held_until - now).total_seconds())
        return render(
            request,
            self.template_name,
            {"payment": payment, "slot": payment.slot, "remaining_seconds": remaining_sec},
        )

    def post(self, request):
        payment_id = request.session.get("pending_payment_id")
        payment = get_object_or_404(Payment, pk=payment_id, patient=request.user.patient_profile)
        outcome = request.POST.get("outcome", "success")

        payload = json.dumps(
            {
                "order_id": payment.gateway_order_id,
                "payment_id": f"pay_{uuid.uuid4().hex[:12]}",
                "status": "failed" if outcome == "failed" else "captured",
            }
        ).encode("utf-8")
        secret = (getattr(settings, "GATEWAY_WEBHOOK_SECRET", "") or "dev-webhook-secret").encode("utf-8")
        sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()

        updated = handle_gateway_webhook(payload, sig)
        if updated.status == Payment.Status.FAILED:
            return render(request, "payments/payment_failed.html", {"payment": updated}, status=402)
        if updated.status in (Payment.Status.REFUND_DUE, Payment.Status.REFUNDED):
            request.session.pop("pending_booking", None)
            request.session.pop("pending_payment_id", None)
            return render(
                request,
                "appointments/slot_taken.html",
                {"slot": updated.slot, "open_slots": get_open_slots(updated.slot.doctor, updated.slot.date)[:4]},
                status=409,
            )

        request.session.pop("pending_booking", None)
        request.session.pop("pending_payment_id", None)
        return redirect("appointments:confirmation_slip", reference=updated.appointment.reference)


@method_decorator(csrf_exempt, name="dispatch")
class GatewayWebhookView(View):
    def post(self, request):
        sig = request.headers.get("X-Razorpay-Signature", "")
        try:
            payment = handle_gateway_webhook(request.body, sig)
            return JsonResponse({"status": payment.status, "payment_id": payment.id})
        except GatewaySignatureError:
            return HttpResponse("Invalid signature", status=400)
        except Payment.DoesNotExist:
            return HttpResponse("Unknown order", status=404)


class ReceiptDownloadView(PatientRequiredMixin, View):
    def get(self, request, payment_id):
        payment = get_object_or_404(
            Payment.objects.select_related("appointment", "patient", "slot__doctor__user", "slot__doctor__department"),
            pk=payment_id,
            patient=request.user.patient_profile,
        )
        return render(request, "payments/receipt.html", {"payment": payment})


class AdminPaymentsView(AdminRequiredMixin, View):
    def get(self, request):
        today = timezone.localdate()
        clinic = get_user_clinic(request.user)
        qs = Payment.objects.select_related("appointment", "patient", "slot__doctor__user").all()
        if clinic:
            qs = qs.filter(slot__doctor__clinic=clinic)
        method_f = request.GET.get("method", "")
        status_f = request.GET.get("status", "")
        q = (request.GET.get("q") or "").strip()
        if method_f:
            qs = qs.filter(method=method_f)
        if status_f:
            qs = qs.filter(status=status_f)
        if q:
            qs = qs.filter(Q(patient__full_name__icontains=q) | Q(appointment__reference__icontains=q))

        if request.GET.get("export") == "csv":
            resp = HttpResponse(content_type="text/csv")
            resp["Content-Disposition"] = 'attachment; filename="halcyon_payments.csv"'
            writer = csv.writer(resp)
            writer.writerow(["ID", "Booking", "Patient", "Method", "Amount", "Status", "Created"])
            for p in qs[:500]:
                writer.writerow([
                    p.id,
                    p.appointment.reference if p.appointment else "-",
                    p.patient.full_name,
                    p.get_method_display(),
                    p.amount,
                    p.get_status_display(),
                    p.created_at.strftime("%Y-%m-%d %H:%M"),
                ])
            return resp

        collected_today = (
            Payment.objects.filter(status=Payment.Status.PAID, paid_at__date=today).aggregate(s=Sum("amount"))["s"] or 0
        )
        to_collect_desk = (
            Payment.objects.filter(status=Payment.Status.PAY_AT_DESK).aggregate(s=Sum("amount"))["s"] or 0
        )
        refunds_waiting = (
            Payment.objects.filter(status=Payment.Status.REFUND_DUE).aggregate(s=Sum("amount"))["s"] or 0
        )
        failed_count = Payment.objects.filter(status=Payment.Status.FAILED).count()

        return render(
            request,
            "payments/admin_payments.html",
            {
                "payments": qs[:100],
                "collected_today": collected_today,
                "to_collect_desk": to_collect_desk,
                "refunds_waiting": refunds_waiting,
                "failed_count": failed_count,
                "method_f": method_f,
                "status_f": status_f,
                "q": q,
            },
        )

    def post(self, request):
        action = request.POST.get("action")
        payment = get_object_or_404(Payment, pk=request.POST.get("payment_id"))
        if action == "mark_received":
            mark_desk_payment_received(payment, request.user)
            messages.success(request, f"Marked ₹{payment.amount} received at desk.")
        elif action == "issue_refund":
            issue_refund(payment, request.user)
            messages.success(request, f"Processed refund of ₹{payment.amount}.")
        elif action == "send_link":
            recipient = payment.patient.email or (payment.appointment.contact_email if payment.appointment else "")
            if recipient:
                link = request.build_absolute_uri("/book/payment/")
                send_mail(
                    subject="Complete your Halcyon appointment payment",
                    message=f"Your previous payment attempt did not complete. Please retry here:\n\n{link}",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[recipient],
                )
                messages.success(request, f"Sent payment link to {recipient}.")
            else:
                messages.error(request, "No email address on file for this patient.")
        return redirect("payments:admin_payments")
