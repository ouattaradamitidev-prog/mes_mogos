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


class PhoneChangeForm(PhoneForm):
    """Nouveau numéro : il ne doit appartenir à aucun autre compte."""

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["phone"].label = "Nouveau numéro de téléphone"

    def clean_phone(self):
        from .models import User

        phone = super().clean_phone()
        if phone == self.user.phone:
            raise forms.ValidationError("C'est déjà votre numéro actuel.")
        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError(
                "Ce numéro est déjà utilisé par un autre compte. Contactez le support si c'est bien le vôtre."
            )
        return phone


class CurrentPhoneForm(PhoneForm):
    """Étape de contrôle avant le changement de numéro : l'utilisateur
    retape le numéro de SON compte. Aucun code n'est envoyé."""

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["phone"].label = "Votre numéro actuel"
        self.fields["phone"].help_text = "Le numéro avec lequel vous vous êtes connecté(e)."

    def clean_phone(self):
        phone = super().clean_phone()
        # Il doit s'agir du numéro de ce compte, pas seulement d'un numéro
        # présent dans la base (sinon n'importe quel numéro connu suffirait).
        if phone != self.user.phone:
            raise forms.ValidationError("Ce numéro ne correspond pas à votre compte.")
        return phone
