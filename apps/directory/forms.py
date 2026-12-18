from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.forms import MOBILE_RE, normalize_mobile
from apps.accounts.models import User
from .models import Department, DoctorProfile


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "description", "building_block", "floor", "is_active", "show_for_booking"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "building_block": forms.TextInput(attrs={"class": "form-control"}),
            "floor": forms.TextInput(attrs={"class": "form-control"}),
        }


class DoctorCreateForm(forms.Form):
    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}))
    mobile = forms.CharField(max_length=15, widget=forms.TextInput(attrs={"class": "form-control"}))
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Leave blank for default"}),
    )
    department = forms.ModelChoiceField(
        queryset=Department.objects.all(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    speciality = forms.CharField(max_length=120, widget=forms.TextInput(attrs={"class": "form-control"}))
    qualification = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    experience_years = forms.IntegerField(min_value=0, widget=forms.NumberInput(attrs={"class": "form-control"}))
    consultation_fee = forms.IntegerField(min_value=0, widget=forms.NumberInput(attrs={"class": "form-control"}))
    room = forms.CharField(max_length=100, widget=forms.TextInput(attrs={"class": "form-control"}))
    slot_minutes = forms.ChoiceField(
        choices=DoctorProfile.SLOT_DURATION_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    bio = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}))
    is_active = forms.BooleanField(required=False, initial=True)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("A user with this email already exists.")
        return email

    def clean_mobile(self):
        raw = self.cleaned_data["mobile"].strip()
        if not MOBILE_RE.match(raw):
            raise ValidationError("Enter a valid 10-digit Indian mobile number.")
        norm = normalize_mobile(raw)
        if User.objects.filter(mobile=norm).exists():
            raise ValidationError("A user with this mobile already exists.")
        return norm
