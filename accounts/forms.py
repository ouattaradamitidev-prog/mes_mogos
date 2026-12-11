from django import forms
from django.core.exceptions import ValidationError

from .phone import normalize_phone


class PhoneForm(forms.Form):
    phone = forms.CharField(
        label="Numéro de téléphone",
        max_length=25,
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel", "placeholder": "07 00 00 00 00"}),
    )

    def clean_phone(self):
        try:
            return normalize_phone(self.cleaned_data["phone"])
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)


class CodeForm(forms.Form):
    code = forms.CharField(
        label="Code reçu par SMS",
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code", "pattern": "[0-9]*"}),
    )
