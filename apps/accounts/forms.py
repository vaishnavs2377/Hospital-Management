import re
from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.patients.models import PatientProfile
from .models import User

MOBILE_RE = re.compile(r"^(\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}$")


def normalize_mobile(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 10:
        return f"+91 {digits[:5]} {digits[5:]}"
    return (raw or "").strip()


class SignInForm(forms.Form):
    selected_role = forms.CharField(widget=forms.HiddenInput(), required=False, initial="patient")
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "name@example.com"})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "••••••••••"})
    )
    remember_email = forms.BooleanField(required=False, label="Remember my email")

    def clean(self):
        cleaned = super().clean()
        email = (cleaned.get("email") or "").strip().lower()
        password = cleaned.get("password")
        if email and password:
            user = authenticate(email=email, password=password)
            if user is None:
                raise ValidationError("Invalid email or password.")
            if not user.is_active:
                raise ValidationError("This account is inactive. Please contact reception.")
            cleaned["user"] = user
        return cleaned


class PatientRegisterForm(forms.Form):
    GENDER_CHOICES = [("Female", "Female"), ("Male", "Male"), ("Other", "Other")]

    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Kavya Nair"}),
    )
    date_of_birth = forms.DateField(
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"})
    )
    gender = forms.ChoiceField(choices=GENDER_CHOICES, widget=forms.RadioSelect())
    mobile = forms.CharField(
        max_length=15,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "+91 98450 12345", "data-check-unique": "mobile"}
        ),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "name@example.com", "data-check-unique": "email"}
        )
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "At least 8 characters"})
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Confirm password"})
    )
    emergency_contact_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional"}),
    )
    emergency_contact_phone = forms.CharField(
        max_length=15,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional"}),
    )
    terms_accepted = forms.BooleanField(
        required=True,
        label="I agree to the terms and the privacy notice",
    )

    def clean_date_of_birth(self):
        dob = self.cleaned_data["date_of_birth"]
        if dob >= timezone.localdate():
            raise ValidationError("Date of birth must be in the past.")
        return dob

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("This email is already registered. Sign in or reset your password.")
        return email

    def clean_mobile(self):
        raw = self.cleaned_data["mobile"].strip()
        if not MOBILE_RE.match(raw):
            raise ValidationError("Enter a valid 10-digit Indian mobile number.")
        norm = normalize_mobile(raw)
        if User.objects.filter(mobile=norm).exists():
            raise ValidationError("This mobile number is already registered.")
        return norm

    def clean(self):
        cleaned = super().clean()
        pw = cleaned.get("password")
        cpw = cleaned.get("confirm_password")
        if pw and cpw and pw != cpw:
            self.add_error("confirm_password", "Passwords do not match.")
        if pw:
            dummy_user = User(
                email=cleaned.get("email", ""),
                full_name=cleaned.get("full_name", ""),
                mobile=cleaned.get("mobile", ""),
            )
            try:
                validate_password(pw, user=dummy_user)
            except ValidationError as exc:
                self.add_error("password", exc)

        mobile = cleaned.get("mobile")
        dob = cleaned.get("date_of_birth")
        if mobile:
            walk_in = PatientProfile.objects.filter(mobile=mobile, user__isnull=True).first()
            if walk_in:
                if walk_in.date_of_birth and dob != walk_in.date_of_birth:
                    self.add_error(
                        "mobile",
                        "This mobile matches an existing clinic record, but the date of birth does not match. Please contact reception.",
                    )
                else:
                    cleaned["existing_walk_in"] = walk_in
        return cleaned


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "name@example.com"})
    )


class SetNewPasswordForm(forms.Form):
    new_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "At least 8 characters"})
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Confirm password"})
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        pw = cleaned.get("new_password")
        cpw = cleaned.get("confirm_password")
        if pw and cpw and pw != cpw:
            self.add_error("confirm_password", "Passwords do not match.")
        if pw:
            try:
                validate_password(pw, user=self.user)
            except ValidationError as exc:
                self.add_error("new_password", exc)
        return cleaned


class ClinicRegisterForm(forms.Form):
    clinic_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Lakshmi Hospital"}))
    city = forms.CharField(max_length=80, initial="Palakkad", widget=forms.TextInput(attrs={"class": "form-control"}))
    address = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Chittur Road, Palakkad 678013"}))
    clinic_phone = forms.CharField(max_length=20, required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "0491 254 4567"}))
    hours_summary = forms.CharField(max_length=120, initial="Mon–Sat 9:00 to 18:00", widget=forms.TextInput(attrs={"class": "form-control"}))
    admin_name = forms.CharField(max_length=150, label="Administrator full name", widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}))
    mobile = forms.CharField(max_length=15, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "+91 98450 12345"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control"}))
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control"}))

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("This email is already registered.")
        return email

    def clean_mobile(self):
        raw = self.cleaned_data["mobile"].strip()
        if not MOBILE_RE.match(raw):
            raise ValidationError("Enter a valid 10-digit Indian mobile number.")
        norm = normalize_mobile(raw)
        if User.objects.filter(mobile=norm).exists():
            raise ValidationError("This mobile number is already registered.")
        return norm

    def clean(self):
        cleaned = super().clean()
        pw, cpw = cleaned.get("password"), cleaned.get("confirm_password")
        if pw and cpw and pw != cpw:
            self.add_error("confirm_password", "Passwords do not match.")
        if pw:
            try:
                validate_password(pw)
            except ValidationError as exc:
                self.add_error("password", exc)
        return cleaned


class DoctorRegisterForm(forms.Form):
    from apps.directory.models import Clinic, Department, DoctorProfile

    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Dr. Anjali Nair"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}))
    mobile = forms.CharField(max_length=15, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "+91 98450 12345"}))
    department = forms.ModelChoiceField(queryset=Department.objects.filter(is_active=True), widget=forms.Select(attrs={"class": "form-select"}))
    clinic = forms.ModelChoiceField(
        queryset=Clinic.objects.filter(is_active=True),
        required=False,
        empty_label="-- Independent / Create my own clinic below --",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    new_clinic_name = forms.CharField(max_length=150, required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "If independent, clinic name"}))
    new_clinic_address = forms.CharField(max_length=255, required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Clinic address in Palakkad"}))
    speciality = forms.CharField(max_length=120, widget=forms.TextInput(attrs={"class": "form-control"}))
    qualification = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "MBBS, MD"}))
    experience_years = forms.IntegerField(min_value=0, initial=5, widget=forms.NumberInput(attrs={"class": "form-control"}))
    consultation_fee = forms.IntegerField(min_value=0, initial=700, widget=forms.NumberInput(attrs={"class": "form-control"}))
    slot_minutes = forms.ChoiceField(choices=DoctorProfile.SLOT_DURATION_CHOICES, initial=30, widget=forms.Select(attrs={"class": "form-select"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control"}))
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control"}))

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("This email is already registered.")
        return email

    def clean_mobile(self):
        raw = self.cleaned_data["mobile"].strip()
        if not MOBILE_RE.match(raw):
            raise ValidationError("Enter a valid 10-digit Indian mobile number.")
        norm = normalize_mobile(raw)
        if User.objects.filter(mobile=norm).exists():
            raise ValidationError("This mobile number is already registered.")
        return norm

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("clinic") and not (cleaned.get("new_clinic_name") or "").strip():
            raise ValidationError("Please select an existing clinic or enter your clinic name.")
        pw, cpw = cleaned.get("password"), cleaned.get("confirm_password")
        if pw and cpw and pw != cpw:
            self.add_error("confirm_password", "Passwords do not match.")
        if pw:
            try:
                validate_password(pw)
            except ValidationError as exc:
                self.add_error("password", exc)
        return cleaned
