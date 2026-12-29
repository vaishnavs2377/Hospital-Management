from datetime import time as dt_time
import time
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views import View
from django_ratelimit.decorators import ratelimit

from apps.directory.models import Clinic, DoctorProfile
from apps.patients.models import PatientProfile
from apps.scheduling.models import WorkingHours
from apps.scheduling.services import generate_slots
from .forms import (
    ClinicRegisterForm,
    DoctorRegisterForm,
    PasswordResetRequestForm,
    PatientRegisterForm,
    SetNewPasswordForm,
    SignInForm,
    normalize_mobile,
)
from .models import User

ROLE_HOME = {
    User.Role.PATIENT: "/dashboard/",
    User.Role.DOCTOR: "/doctor/today/",
    User.Role.ADMIN: "/admin/",
}


@method_decorator(ratelimit(key="ip", rate="10/m", method="POST", block=False), name="post")
class SignInView(View):
    template_name = "accounts/sign_in.html"

    def get(self, request):
        if request.user.is_authenticated:
            return redirect(ROLE_HOME.get(request.user.role, "/"))
        remembered = request.COOKIES.get("halcyon_remember_email", "")
        form = SignInForm(initial={"email": remembered, "remember_email": bool(remembered)})
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        if getattr(request, "limited", False):
            messages.error(request, "Too many sign-in attempts. Please wait a minute and try again.")
            return render(request, self.template_name, {"form": SignInForm(request.POST)}, status=429)

        form = SignInForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        user = form.cleaned_data["user"]
        login(request, user)
        request.session["last_activity_ts"] = time.time()

        next_url = request.GET.get("next") or request.POST.get("next")
        target = next_url if (next_url and next_url.startswith("/")) else ROLE_HOME.get(user.role, "/")
        response = redirect(target)

        if form.cleaned_data.get("remember_email"):
            response.set_cookie("halcyon_remember_email", user.email, max_age=60 * 60 * 24 * 30, samesite="Lax")
        else:
            response.delete_cookie("halcyon_remember_email")
        return response


class SignOutView(View):
    def post(self, request):
        logout(request)
        resp = redirect("/sign-in/")
        resp.delete_cookie("halcyon_session_active")
        return resp


class RegisterView(View):
    template_name = "accounts/register.html"

    def get(self, request):
        if request.user.is_authenticated:
            return redirect(ROLE_HOME.get(request.user.role, "/"))
        return render(request, self.template_name, {"form": PatientRegisterForm()})

    @transaction.atomic
    def post(self, request):
        form = PatientRegisterForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        data = form.cleaned_data
        user = User.objects.create_user(
            email=data["email"],
            password=data["password"],
            role=User.Role.PATIENT,
            full_name=data["full_name"],
            mobile=data["mobile"],
            date_of_birth=data["date_of_birth"],
            gender=data["gender"],
        )

        walk_in = data.get("existing_walk_in")
        if walk_in:
            walk_in.user = user
            walk_in.walk_in = False
            walk_in.full_name = data["full_name"]
            walk_in.email = data["email"]
            walk_in.date_of_birth = data["date_of_birth"]
            walk_in.gender = data["gender"]
            walk_in.emergency_contact_name = data.get("emergency_contact_name", "")
            walk_in.emergency_contact_phone = data.get("emergency_contact_phone", "")
            walk_in.save()
        else:
            PatientProfile.objects.create(
                user=user,
                patient_code=PatientProfile.generate_next_code(),
                full_name=data["full_name"],
                mobile=data["mobile"],
                email=data["email"],
                date_of_birth=data["date_of_birth"],
                gender=data["gender"],
                walk_in=False,
                emergency_contact_name=data.get("emergency_contact_name", ""),
                emergency_contact_phone=data.get("emergency_contact_phone", ""),
            )

        login(request, user)
        request.session["last_activity_ts"] = time.time()
        messages.success(request, "Welcome to Halcyon. Your patient account is ready.")
        return redirect("/dashboard/")


class CheckUniqueAPI(View):
    def get(self, request):
        email = (request.GET.get("email") or "").strip().lower()
        mobile = request.GET.get("mobile") or ""
        if email:
            exists = User.objects.filter(email=email).exists()
            return JsonResponse(
                {
                    "field": "email",
                    "exists": exists,
                    "message": "This email is already registered. Sign in or reset your password." if exists else "",
                }
            )
        if mobile:
            norm = normalize_mobile(mobile)
            exists = User.objects.filter(mobile=norm).exists()
            return JsonResponse(
                {
                    "field": "mobile",
                    "exists": exists,
                    "message": "This mobile number is already registered." if exists else "",
                }
            )
        return JsonResponse({"exists": False})


@method_decorator(ratelimit(key="ip", rate="5/m", method="POST", block=False), name="post")
class PasswordResetRequestView(View):
    template_name = "accounts/password_reset.html"

    def get(self, request):
        return render(request, self.template_name, {"form": PasswordResetRequestForm(), "sent": False})

    def post(self, request):
        if getattr(request, "limited", False):
            messages.error(request, "Too many reset requests. Please wait a minute.")
            return render(request, self.template_name, {"form": PasswordResetRequestForm(request.POST)}, status=429)

        form = PasswordResetRequestForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "sent": False}, status=400)

        email = form.cleaned_data["email"].strip().lower()
        user = User.objects.filter(email=email, is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            reset_url = request.build_absolute_uri(
                reverse("accounts:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
            )
            send_mail(
                subject="Reset your Halcyon password",
                message=f"Use this single-use link within 30 minutes to reset your password:\n\n{reset_url}",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
            )
        return render(request, self.template_name, {"form": PasswordResetRequestForm(), "sent": True})


class PasswordResetConfirmView(View):
    template_name = "accounts/password_reset_confirm.html"

    def _get_user_if_valid(self, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return None
        if default_token_generator.check_token(user, token):
            return user
        return None

    def get(self, request, uidb64, token):
        user = self._get_user_if_valid(uidb64, token)
        if not user:
            return redirect("accounts:password_reset_expired")
        return render(request, self.template_name, {"form": SetNewPasswordForm(user)})

    def post(self, request, uidb64, token):
        user = self._get_user_if_valid(uidb64, token)
        if not user:
            return redirect("accounts:password_reset_expired")
        form = SetNewPasswordForm(user, request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)
        user.set_password(form.cleaned_data["new_password"])
        user.save(update_fields=["password"])
        messages.success(request, "Your password has been updated. Please sign in.")
        return redirect("accounts:sign_in")


class PasswordResetExpiredView(View):
    def get(self, request):
        return render(request, "accounts/password_reset_expired.html")


class SessionExpiredView(View):
    def get(self, request):
        has_pending = bool(request.session.get("pending_booking"))
        return render(request, "accounts/session_expired.html", {"has_pending": has_pending})


class ClinicRegisterView(View):
    template_name = "accounts/register_clinic.html"

    def get(self, request):
        return render(request, self.template_name, {"form": ClinicRegisterForm()})

    @transaction.atomic
    def post(self, request):
        form = ClinicRegisterForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)
        d = form.cleaned_data
        user = User.objects.create_user(
            email=d["email"],
            password=d["password"],
            role=User.Role.ADMIN,
            full_name=d["admin_name"],
            mobile=d["mobile"],
        )
        clinic = Clinic.objects.create(
            name=d["clinic_name"],
            city=d["city"],
            address=d["address"],
            phone=d["clinic_phone"] or d["mobile"],
            hours_summary=d["hours_summary"],
            owner=user,
        )
        login(request, user)
        request.session["last_activity_ts"] = time.time()
        messages.success(request, f"{clinic.name} is registered. Add doctors and set schedules from your clinic workspace.")
        return redirect("/admin/")


class DoctorRegisterView(View):
    template_name = "accounts/register_doctor.html"

    def get(self, request):
        return render(request, self.template_name, {"form": DoctorRegisterForm()})

    @transaction.atomic
    def post(self, request):
        form = DoctorRegisterForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)
        d = form.cleaned_data
        user = User.objects.create_user(
            email=d["email"],
            password=d["password"],
            role=User.Role.DOCTOR,
            full_name=d["full_name"],
            mobile=d["mobile"],
        )
        clinic = d.get("clinic")
        if not clinic:
            clinic = Clinic.objects.create(
                name=d["new_clinic_name"].strip(),
                city="Palakkad",
                address=(d.get("new_clinic_address") or "Palakkad, Kerala").strip(),
                phone=d["mobile"],
                owner=user,
            )
        doc = DoctorProfile.objects.create(
            user=user,
            department=d["department"],
            clinic=clinic,
            speciality=d["speciality"],
            qualification=d["qualification"],
            experience_years=d["experience_years"],
            consultation_fee=d["consultation_fee"],
            room=f"{clinic.name}, {clinic.address}",
            slot_minutes=int(d["slot_minutes"]),
            is_active=True,
        )
        for wd in (0, 1, 2, 3, 4):
            WorkingHours.objects.create(doctor=doc, weekday=wd, start=dt_time(9, 0), end=dt_time(13, 0))
        generate_slots(doctor=doc)
        login(request, user)
        request.session["last_activity_ts"] = time.time()
        messages.success(request, f"Welcome {doc.full_name}. Your 30-day schedule is live.")
        return redirect("/doctor/today/")
