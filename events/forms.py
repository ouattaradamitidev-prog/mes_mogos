from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import slugify

from accounts.phone import normalize_phone

from .models import RESERVED_SLUGS, CardTemplate, Ceremony, Event, EventMember, Guest


class ColorInput(forms.TextInput):
    input_type = "color"


class EventCreateForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ["event_type", "title", "message", "primary_color", "secondary_color", "invite_mode"]
        widgets = {
            "event_type": forms.RadioSelect,
            "invite_mode": forms.RadioSelect,
            "message": forms.Textarea(attrs={"rows": 3}),
            "primary_color": ColorInput,
            "secondary_color": ColorInput,
        }
        labels = {"title": "Nom de l'événement"}
        help_texts = {"title": "Par exemple : Mariage d'Awa et Yao"}


class EventSettingsForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = [
            "title",
            "slug",
            "message",
            "cover",
            "primary_color",
            "secondary_color",
            "card_template",
            "invite_mode",
            "menu_options",
            "max_companions",
            "gallery_enabled",
        ]
        widgets = {
            "invite_mode": forms.RadioSelect,
            "message": forms.Textarea(attrs={"rows": 3}),
            "primary_color": ColorInput,
            "secondary_color": ColorInput,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        event = self.instance
        self.fields["card_template"].queryset = CardTemplate.objects.filter(
            event_type=event.event_type, is_active=True
        )
        self.fields["card_template"].empty_label = "Modèle par défaut"
        if not event.plan.custom_slug:
            self.fields["slug"].disabled = True
            self.fields["slug"].help_text = "Adresse personnalisée disponible avec la formule Prestige."

    def clean_slug(self):
        slug = slugify(self.cleaned_data["slug"])
        if not slug or slug in RESERVED_SLUGS:
            raise ValidationError("Cette adresse n'est pas disponible.")
        if Event.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Cette adresse est déjà prise.")
        return slug


class CeremonyForm(forms.ModelForm):
    class Meta:
        model = Ceremony
        fields = ["name", "date", "time", "venue", "address", "latitude", "longitude", "open_registration", "order"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        }
        help_texts = {"latitude": "Optionnel : pour un lien Google Maps précis."}


class PhoneField(forms.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("label", "Téléphone")
        kwargs.setdefault("max_length", 25)
        kwargs.setdefault(
            "widget", forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel", "placeholder": "07 00 00 00 00"})
        )
        super().__init__(**kwargs)

    def clean(self, value):
        value = super().clean(value)
        if not value:
            return value
        try:
            return normalize_phone(value)
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)


class GuestRegistrationForm(forms.Form):
    """Inscription par l'invité lui-même : 3 champs essentiels, le reste est
    optionnel."""

    ATTEND_CHOICES = [("oui", "Je serai là"), ("non", "Je ne pourrai pas venir")]

    name = forms.CharField(label="Votre nom", max_length=150)
    phone = PhoneField(label="Votre numéro de téléphone")
    attending = forms.ChoiceField(label="", choices=ATTEND_CHOICES, widget=forms.RadioSelect, initial="oui")
    companions = forms.TypedChoiceField(label="Accompagnants", coerce=int, initial=0)
    ceremonies = forms.ModelMultipleChoiceField(
        label="Cérémonies", queryset=Ceremony.objects.none(), widget=forms.CheckboxSelectMultiple, required=False
    )
    menu = forms.ChoiceField(label="Menu", required=False)

    def __init__(self, *args, event, guest=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.event, self.guest = event, guest
        self.fields["companions"].choices = [(i, str(i)) for i in range(event.max_companions + 1)]
        if user and user.is_authenticated:
            # Numéro déjà vérifié : on ne le redemande pas.
            del self.fields["phone"]
        if guest and guest.added_by_organizer:
            # L'organisateur a déjà choisi ses cérémonies.
            del self.fields["ceremonies"]
        else:
            qs = event.ceremonies.filter(open_registration=True)
            self.fields["ceremonies"].queryset = qs
            if qs.count() <= 1:
                self.fields["ceremonies"].widget = forms.MultipleHiddenInput()
                self.fields["ceremonies"].initial = list(qs.values_list("pk", flat=True))
        if event.menu_choices:
            self.fields["menu"].choices = [("", "—")] + [(m, m) for m in event.menu_choices]
        else:
            del self.fields["menu"]

    def clean(self):
        data = super().clean()
        if data.get("attending") == "oui" and "ceremonies" in self.fields and not data.get("ceremonies"):
            qs = self.fields["ceremonies"].queryset
            if qs.count() == 1:
                data["ceremonies"] = list(qs)
            else:
                self.add_error("ceremonies", "Choisissez au moins une cérémonie.")
        return data


class OrganizerGuestForm(forms.ModelForm):
    """Ajout ou modification d'un invité par l'organisateur (y compris pour
    une personne âgée qui ne s'inscrit pas elle-même)."""

    phone = PhoneField()

    class Meta:
        model = Guest
        fields = ["name", "phone", "companions", "status", "table", "menu", "ceremonies"]
        widgets = {"ceremonies": forms.CheckboxSelectMultiple}

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.event = event
        self.fields["ceremonies"].queryset = event.ceremonies.all()
        self.fields["ceremonies"].required = False
        if not self.instance.pk:
            self.fields["ceremonies"].initial = list(event.ceremonies.values_list("pk", flat=True))

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        qs = Guest.objects.filter(event=self.event, phone=phone)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Ce numéro est déjà dans la liste des invités.")
        return phone

    def save(self, commit=True):
        guest = super().save(commit=False)
        guest.event = self.event
        if not guest.pk:
            guest.added_by_organizer = True
        guest.save()
        # Passe par le modèle intermédiaire pour garder arrived_at existant.
        wanted = set(self.cleaned_data["ceremonies"])
        current = {link.ceremony: link for link in guest.ceremony_links.select_related("ceremony")}
        for ceremony, link in current.items():
            if ceremony not in wanted:
                link.delete()
        for ceremony in wanted - set(current):
            guest.ceremony_links.create(ceremony=ceremony)
        return guest


class BulkGuestForm(forms.Form):
    lines = forms.CharField(
        label="Une ligne par invité : Nom, téléphone",
        widget=forms.Textarea(attrs={"rows": 8, "placeholder": "Awa Koné, 07 00 00 00 01\nYao Kouassi, 05 00 00 00 02"}),
    )


class MemberInviteForm(forms.Form):
    role = forms.ChoiceField(label="Rôle", choices=EventMember.Role.choices)



class CustomCardUploadForm(forms.ModelForm):
    """Envoi du carton conçu par l'organisateur (image JPG ou PNG)."""

    MAX_BYTES = 10 * 1024 * 1024
    MIN_WIDTH = 600

    class Meta:
        model = Event
        fields = ["custom_card"]
        widgets = {"custom_card": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})}
        labels = {"custom_card": "Image de votre carton"}

    def clean_custom_card(self):
        from PIL import Image

        f = self.cleaned_data.get("custom_card")
        if not f:
            raise ValidationError("Choisissez une image.")
        if f.size > self.MAX_BYTES:
            raise ValidationError("Image trop lourde (10 Mo maximum).")
        try:
            with Image.open(f) as img:
                width, height = img.size
                fmt = img.format
        except Exception:
            raise ValidationError("Ce fichier n'est pas une image lisible. Envoyez un JPG ou un PNG.")
        finally:
            f.seek(0)
        if fmt not in ("JPEG", "PNG", "WEBP"):
            raise ValidationError("Format accepté : JPG, PNG ou WEBP. Pour un PDF, exportez-le d'abord en image.")
        if min(width, height) < self.MIN_WIDTH:
            raise ValidationError(f"Image trop petite ({width}×{height} px) : au moins {self.MIN_WIDTH} px de côté pour un QR code lisible.")
        return f


class CardPlacementForm(forms.ModelForm):
    """Position du QR code et du nom de l'invité sur le carton envoyé."""

    class Meta:
        model = Event
        fields = ["qr_x", "qr_y", "qr_size", "print_guest_name", "name_x", "name_y", "name_size", "name_color"]
        widgets = {
            "qr_x": forms.HiddenInput,
            "qr_y": forms.HiddenInput,
            "name_x": forms.HiddenInput,
            "name_y": forms.HiddenInput,
            "qr_size": forms.NumberInput(attrs={"type": "range", "min": 8, "max": 60, "step": 0.5}),
            "name_size": forms.NumberInput(attrs={"type": "range", "min": 1.5, "max": 15, "step": 0.25}),
            "name_color": ColorInput,
        }
        labels = {"qr_size": "Taille du QR code", "name_size": "Taille du nom"}
