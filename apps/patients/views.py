from django.conf import settings
from django.contrib import messages
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views import View

from apps.accounts.forms import normalize_mobile
from apps.accounts.mixins import AdminRequiredMixin, PatientRequiredMixin
from apps.appointments.models import Appointment
from apps.appointments.services import can_patient_cancel
from apps.directory.models import DoctorProfile
from apps.payments.models import Payment
from .forms import PatientProfileForm
from .models import PatientProfile


class PatientDashboardView(PatientRequiredMixin, View):
    def get(self, request):
        patient = PatientProfile.get_or_create_for_user(request.user)
        upcoming = list(
            Appointment.objects.upcoming()
            .filter(patient=patient)
            .select_related("doctor__user", "doctor__department", "slot")
            .order_by("slot__date", "slot__start_time")
        )
        next_appt = upcoming[0] if upcoming else None
        past = (
            Appointment.objects.filter(patient=patient, status__in=[Appointment.Status.COMPLETED, Appointment.Status.NO_SHOW])
            .select_related("doctor__user", "doctor__department", "slot")[:5]
        )
        cancelled = (
            Appointment.objects.filter(patient=patient, status=Appointment.Status.CANCELLED)
            .select_related("doctor__user", "doctor__department", "slot")[:5]
        )
        seen_doc_ids = list(
            Appointment.objects.filter(patient=patient).values_list("doctor_id", flat=True).distinct()[:3]
        )
        book_again = DoctorProfile.objects.filter(id__in=seen_doc_ids, is_active=True).select_related("user", "department")
        return render(
            request,
            "patients/dashboard.html",
            {
                "patient": patient,
                "next_appt": next_appt,
                "next_can_cancel": can_patient_cancel(next_appt) if next_appt else False,
                "upcoming": upcoming,
                "past": past,
                "cancelled": cancelled,
                "book_again": book_again,
            },
        )


class PatientProfileView(PatientRequiredMixin, View):
    template_name = "patients/profile.html"

    def get(self, request):
        patient = PatientProfile.get_or_create_for_user(request.user)
        receipts = Payment.objects.filter(patient=patient).select_related("slot__doctor__department", "appointment")[:10]
        return render(
            request,
            self.template_name,
            {"patient": patient, "form": PatientProfileForm(instance=patient), "receipts": receipts},
        )

    @transaction.atomic
    def post(self, request):
        patient = PatientProfile.get_or_create_for_user(request.user)
        form = PatientProfileForm(request.POST, instance=patient)
        receipts = Payment.objects.filter(patient=patient).select_related("slot__doctor__department", "appointment")[:10]
        if not form.is_valid():
            return render(request, self.template_name, {"patient": patient, "form": form, "receipts": receipts}, status=400)

        profile = form.save()
        user = request.user
        user.full_name = profile.full_name
        user.mobile = profile.mobile
        user.gender = profile.gender
        user.address = profile.address
        user.save(update_fields=["full_name", "mobile", "gender", "address"])
        messages.success(request, "Your profile details were updated.")
        return redirect("patients:profile")


class AdminPatientsView(AdminRequiredMixin, View):
    template_name = "patients/admin_patients.html"

    def get(self, request):
        q = (request.GET.get("q") or "").strip()
        kind = request.GET.get("kind", "all")
        qs = PatientProfile.objects.select_related("user").all()
        if q:
            qs = qs.filter(Q(full_name__icontains=q) | Q(mobile__icontains=q) | Q(patient_code__icontains=q))
        if kind == "online":
            qs = qs.filter(walk_in=False)
        elif kind == "walkin":
            qs = qs.filter(walk_in=True)

        selected = None
        sel_id = request.GET.get("selected")
        if sel_id:
            selected = PatientProfile.objects.filter(pk=sel_id).first()
        elif qs.exists():
            selected = qs.first()

        history = (
            Appointment.objects.filter(patient=selected).select_related("doctor__user", "slot")[:10]
            if selected
            else []
        )
        return render(
            request,
            self.template_name,
            {
                "patients": qs[:100],
                "selected": selected,
                "history": history,
                "q": q,
                "kind": kind,
                "total_online": PatientProfile.objects.filter(walk_in=False).count(),
                "total_walkin": PatientProfile.objects.filter(walk_in=True).count(),
            },
        )

    @transaction.atomic
    def post(self, request):
        action = request.POST.get("action")
        if action == "send_reset":
            pat = get_object_or_404(PatientProfile, pk=request.POST.get("patient_id"))
            if pat.user and pat.user.email:
                uid = urlsafe_base64_encode(force_bytes(pat.user.pk))
                token = default_token_generator.make_token(pat.user)
                reset_url = request.build_absolute_uri(
                    reverse("accounts:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
                )
                send_mail(
                    subject="Reset your Halcyon password",
                    message=f"Reception sent you a single-use password reset link (valid 30 minutes):\n\n{reset_url}",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[pat.user.email],
                )
                messages.success(request, f"Password reset link sent to {pat.user.email}.")
            else:
                messages.error(request, "This walk-in patient does not have an online account.")
            return redirect(f"/admin/patients/?selected={pat.id}")

        # Register walk-in
        full_name = (request.POST.get("full_name") or "").strip()
        mobile = normalize_mobile(request.POST.get("mobile") or "")
        if not full_name or not mobile:
            messages.error(request, "Name and mobile number are required for walk-in registration.")
            return redirect("patients:admin_patients")
        pat, created = PatientProfile.objects.get_or_create(
            mobile=mobile,
            defaults={
                "patient_code": PatientProfile.generate_next_code(),
                "full_name": full_name,
                "gender": request.POST.get("gender", ""),
                "walk_in": True,
            },
        )
        if created:
            messages.success(request, f"Registered walk-in patient {pat.full_name} ({pat.patient_code}).")
        else:
            messages.info(request, f"Found existing patient {pat.full_name} ({pat.patient_code}).")
        return redirect(f"/admin/patients/?selected={pat.id}")


class PatientLookupAPI(AdminRequiredMixin, View):
    def get(self, request):
        raw = (request.GET.get("mobile") or "").strip()
        norm = normalize_mobile(raw)
        pat = PatientProfile.objects.filter(Q(mobile=norm) | Q(mobile__icontains=raw)).first()
        if not pat:
            return JsonResponse({"found": False})
        return JsonResponse(
            {
                "found": True,
                "id": pat.id,
                "patient_code": pat.patient_code,
                "full_name": pat.full_name,
                "mobile": pat.mobile,
                "walk_in": pat.walk_in,
            }
        )
