from django import forms


class VisitDetailsForm(forms.Form):
    VISIT_TYPE_CHOICES = [
        ("First consultation", "First consultation"),
        ("Follow-up", "Follow-up"),
        ("Report review", "Report review"),
        ("Routine check", "Routine check"),
        ("Something else", "Something else"),
    ]

    visit_type = forms.ChoiceField(choices=VISIT_TYPE_CHOICES, initial="First consultation")
    reason = forms.CharField(
        max_length=300,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "maxlength": "300",
                "placeholder": "Brief reason for visit (do not include test results)",
            }
        ),
    )
    contact_mobile = forms.CharField(max_length=15, widget=forms.TextInput(attrs={"class": "form-control"}))
    contact_email = forms.EmailField(required=False, widget=forms.EmailInput(attrs={"class": "form-control"}))
    acknowledge_policy = forms.BooleanField(
        required=True,
        label="I understand that cancelling within 2 hours of the slot needs a call to reception.",
    )
