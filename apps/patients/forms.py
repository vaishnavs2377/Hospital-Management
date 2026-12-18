from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.forms import MOBILE_RE, normalize_mobile
from apps.accounts.models import User
from .models import PatientProfile


class PatientProfileForm(forms.ModelForm):
    GENDER_CHOICES = [("Female", "Female"), ("Male", "Male"), ("Other", "Other")]
    gender = forms.ChoiceField(choices=GENDER_CHOICES, widget=forms.Select(attrs={"class": "form-select"}))

    class Meta:
        model = PatientProfile
        fields = ["full_name", "mobile", "gender", "address", "emergency_contact_name", "emergency_contact_phone"]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "mobile": forms.TextInput(attrs={"class": "form-control"}),
            "address": forms.TextInput(attrs={"class": "form-control"}),
            "emergency_contact_name": forms.TextInput(attrs={"class": "form-control"}),
            "emergency_contact_phone": forms.TextInput(attrs={"class": "form-control"}),
        }

    def clean_mobile(self):
        raw = self.cleaned_data["mobile"].strip()
        if not MOBILE_RE.match(raw):
            raise ValidationError("Enter a valid 10-digit Indian mobile number.")
        norm = normalize_mobile(raw)
        if PatientProfile.objects.filter(mobile=norm).exclude(pk=self.instance.pk).exists():
            raise ValidationError("This mobile number is already registered.")
        if self.instance.user_id and User.objects.filter(mobile=norm).exclude(pk=self.instance.user_id).exists():
            raise ValidationError("This mobile number is already registered.")
        return norm
