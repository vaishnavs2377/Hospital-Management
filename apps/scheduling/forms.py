from django import forms
from django.core.exceptions import ValidationError

from apps.directory.models import DoctorProfile
from .models import Holiday, Leave, WorkingHours


class WorkingHoursForm(forms.Form):
    doctor = forms.ModelChoiceField(
        queryset=DoctorProfile.objects.filter(is_active=True),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    weekday = forms.ChoiceField(
        choices=WorkingHours.WEEKDAYS,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    start = forms.TimeField(widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}))
    end = forms.TimeField(widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start") and cleaned.get("end") and cleaned["end"] <= cleaned["start"]:
            raise ValidationError("End time must be after start time.")
        return cleaned


class LeaveForm(forms.Form):
    doctor = forms.ModelChoiceField(
        queryset=DoctorProfile.objects.filter(is_active=True),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    from_date = forms.DateField(widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))
    to_date = forms.DateField(widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))
    full_day = forms.BooleanField(required=False, initial=True)
    start_time = forms.TimeField(
        required=False, widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"})
    )
    end_time = forms.TimeField(
        required=False, widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"})
    )
    reason = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"class": "form-control"}))

    def clean(self):
        cleaned = super().clean()
        fd, td = cleaned.get("from_date"), cleaned.get("to_date")
        if fd and td and td < fd:
            raise ValidationError("End date cannot be before start date.")
        if not cleaned.get("full_day"):
            st, et = cleaned.get("start_time"), cleaned.get("end_time")
            if not st or not et or et <= st:
                raise ValidationError("Partial-day leave requires valid start and end times.")
        return cleaned


class HolidayForm(forms.ModelForm):
    class Meta:
        model = Holiday
        fields = ["date", "name"]
        widgets = {
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Christmas Day"}),
        }
