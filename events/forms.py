from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.db import transaction
from django.utils.text import slugify

from accounts.phone import normalize_phone
from accounts.validators import clean_full_name

from .models import RESERVED_SLUGS, CardTemplate, Ceremony, Event, EventMember, EventType, Guest


class MarkedRequiredBoundField(forms.BoundField):
    """Affiche l'astérisque « obligatoire » sur un champ dont l'obligation
    dépend d'un autre champ (vérifiée dans clean())."""

    def css_classes(self, extra_classes=None):
        classes = super().css_classes(extra_classes)
        return f"{classes} {self.form.required_css_class}".strip()


class ColorInput(forms.TextInput):
    input_type = "color"


class EventCreateForm(forms.ModelForm):
    """Création d'un événement. La date, l'heure et le lieu sont obligatoires :
    ils remplissent la première cérémonie (compte à rebours, rappels SMS,
    lien Google Maps). Les autres cérémonies se complètent ensuite."""

    required_css_class = "required"

    date = forms.DateField(
        label="Date de l'événement",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text="Date de la première cérémonie. Vous préciserez les autres ensuite.",
    )
    time = forms.TimeField(label="Heure", widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    venue = forms.CharField(
        label="Lieu",
        max_length=200,
        help_text="Par exemple : Espace Latrille Events, Cocody",
    )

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

    # Profil organisateur : ajouté seulement tant qu'il est incomplet,
    # c'est-à-dire en pratique au premier événement.
    PROFILE_FIELDS = ["organizer_name", "organizer_email", "company", "accept_terms"]

    def __init__(self, *args, user, **kwargs):
        kwargs.setdefault("label_suffix", "")  # l'astérisque suit le libellé
        super().__init__(*args, **kwargs)
        self.user = user
        # Pas de fausse option « Choisir une option » cochée d'avance :
        # l'organisateur doit choisir le type lui-même.
        self.fields["event_type"].choices = EventType.choices
        if not user.organizer_profile_complete:
            self.fields["organizer_name"] = forms.CharField(
                label="Votre nom complet", max_length=150, initial=user.name, help_text="Prénom et nom."
            )
            self.fields["organizer_email"] = forms.EmailField(
                label="Votre e-mail",
                initial=user.email,
                help_text="Pour vos reçus de paiement et le support.",
                widget=forms.EmailInput(attrs={"autocomplete": "email"}),
            )
            self.fields["company"] = forms.CharField(
                label="Entreprise ou organisation",
                max_length=150,
                required=False,
                initial=user.company,
                help_text="Facultatif : si vous organisez pour une entreprise ou à titre professionnel.",
            )
            if user.terms_accepted_at is None:
                self.fields["accept_terms"] = forms.BooleanField(
                    label=format_html(
                        'J\'accepte les <a href="{}" target="_blank" rel="noopener">conditions d\'utilisation '
                        "et la politique de données personnelles</a>",
                        reverse("legal"),
                    ),
                    error_messages={"required": "Vous devez accepter les conditions pour créer un événement."},
                )
        # Ordre d'affichage : l'organisateur, puis le quoi, le quand, le où.
        self.order_fields(self.PROFILE_FIELDS + ["event_type", "title", "date", "time", "venue"])

    @property
    def profile_fields(self):
        return [self[name] for name in self.PROFILE_FIELDS if name in self.fields]

    @property
    def event_fields(self):
        return [self[name] for name in self.fields if name not in self.PROFILE_FIELDS]

    def clean_organizer_name(self):
        return clean_full_name(self.cleaned_data["organizer_name"])

    def event_data(self):
        """Données à passer à create_event() : sans le profil."""
        return {k: v for k, v in self.cleaned_data.items() if k not in self.PROFILE_FIELDS}

    def save_profile(self):
        user, data, changed = self.user, self.cleaned_data, []
        for field, key in [("name", "organizer_name"), ("email", "organizer_email"), ("company", "company")]:
            value = data[key].strip() if key in data else None
            if field == "email" and value is not None:
                value = value.lower()
            if value is not None and getattr(user, field) != value:
                setattr(user, field, value)
                changed.append(field)
        if "email" in changed and user.email_verified_at:
            # Nouvelle adresse : elle devra être confirmée à son tour.
            user.email_verified_at = None
            changed.append("email_verified_at")
        if data.get("accept_terms") and user.terms_accepted_at is None:
            user.terms_accepted_at = timezone.now()
            changed.append("terms_accepted_at")
        if changed:
            user.save(update_fields=changed)

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if len(title) < 3:
            raise ValidationError("Donnez un nom à votre événement (3 caractères au moins).")
        return title

    def clean_venue(self):
        venue = self.cleaned_data["venue"].strip()
        if len(venue) < 2:
            raise ValidationError("Indiquez le lieu de l'événement.")
        return venue

    def clean_date(self):
        from django.utils import timezone

        value = self.cleaned_data["date"]
        if value < timezone.localdate():
            raise ValidationError("La date ne peut pas être passée.")
        return value


def reduce_cover(upload, max_bytes=10 * 1024 * 1024, max_pixels=40_000_000, width=1600):
    """Photo de couverture : mêmes limites que l'image du carton, puis
    version réduite (largeur WIDTH, JPEG). C'est elle qui est envoyée à
    chaque invité et décodée pour chaque carton : une photo de téléphone de
    8 Mo en pèse ainsi environ 300 Ko."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image, ImageOps

    if upload.size > max_bytes:
        raise ValidationError("Image trop lourde (10 Mo maximum).")
    try:
        with Image.open(upload) as img:
            if img.width * img.height > max_pixels:
                raise ValidationError("Image trop grande : 40 mégapixels au maximum.")
            img.draft("RGB", (width, width))  # JPEG : décodage directement réduit
            img = ImageOps.exif_transpose(img)  # photo de téléphone tenue en hauteur
            img = img.convert("RGB")
            img.thumbnail((width, width * 2))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=85, optimize=True, progressive=True)
    except ValidationError:
        raise
    except Exception:
        raise ValidationError("Image illisible : envoyez une photo JPEG, PNG ou WebP.")
    return SimpleUploadedFile("couverture.jpg", out.getvalue(), content_type="image/jpeg")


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
            del self.fields["slug"]
        if not event.plan.gallery:
            del self.fields["gallery_enabled"]

    def clean_cover(self):
        from django.core.files.uploadedfile import UploadedFile

        cover = self.cleaned_data.get("cover")
        if isinstance(cover, UploadedFile):  # nouvelle photo (sinon : inchangée ou retirée)
            return reduce_cover(cover)
        return cover

    def clean_slug(self):
        slug = slugify(self.cleaned_data["slug"])
        if not slug or slug in RESERVED_SLUGS:
            raise ValidationError("Cette adresse n'est pas disponible.")
        if Event.slug_taken(slug, exclude_event=self.instance):
            raise ValidationError("Cette adresse est déjà prise.")
        return slug

    def save(self, commit=True):
        with transaction.atomic():  # nouvelle adresse et redirection ensemble
            if "slug" in self.changed_data:
                self.instance.change_slug(self.instance.slug)
            return super().save(commit)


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

    required_css_class = "required"

    name = forms.CharField(
        label="Votre nom complet", max_length=150, help_text="Prénom et nom, pour que l'organisateur vous reconnaisse."
    )
    phone = PhoneField(label="Votre numéro de téléphone")
    attending = forms.ChoiceField(label="", choices=ATTEND_CHOICES, widget=forms.RadioSelect, initial="oui")
    # Obligatoire si l'invité vient (contrôlé dans clean) : pas de valeur
    # par défaut, l'invité choisit lui-même.
    companions = forms.TypedChoiceField(
        label="Nombre d'accompagnants", coerce=int, empty_value=None, required=False,
        bound_field_class=MarkedRequiredBoundField,
        help_text="Personnes qui viennent avec vous, vous non compris.",
    )
    # Au moins une si l'invité vient (contrôlé dans clean).
    ceremonies = forms.ModelMultipleChoiceField(
        label="Cérémonies auxquelles vous assisterez",
        queryset=Ceremony.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        bound_field_class=MarkedRequiredBoundField,
    )
    menu = forms.ChoiceField(label="Menu", required=False)

    def __init__(self, *args, event, guest=None, user=None, **kwargs):
        kwargs.setdefault("label_suffix", "")  # l'astérisque suit le libellé
        super().__init__(*args, **kwargs)
        self.event, self.guest = event, guest
        if event.max_companions:
            self.fields["companions"].choices = [("", "— Choisissez —")] + [
                (i, str(i)) for i in range(min(event.max_companions, Event.MAX_COMPANIONS) + 1)
            ]
        else:
            # Aucun accompagnant permis : rien à demander.
            self.fields["companions"].choices = [(0, "0")]
            self.fields["companions"].widget = forms.HiddenInput()
            self.fields["companions"].initial = 0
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

    def clean_name(self):
        return clean_full_name(self.cleaned_data["name"])

    def clean(self):
        data = super().clean()
        if data.get("attending") == "oui" and data.get("companions") is None and "companions" not in self.errors:
            self.add_error("companions", "Indiquez combien de personnes vous accompagnent (0 si vous venez seul(e)).")
        if data.get("attending") != "oui":
            data["companions"] = 0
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

    def clean(self):
        data = super().clean()
        if data.get("status") == Guest.Status.CONFIRMED:
            seats = 1 + (data.get("companions") or 0)
            if self.event.exceeds_guest_limit(self.instance, seats):
                raise ValidationError(
                    "La limite d'invités de la formule serait dépassée. "
                    "Passez à une formule supérieure ou laissez cet invité en attente."
                )
        return data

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
    MAX_LINES = 1000

    lines = forms.CharField(
        label="Une ligne par invité : Nom, téléphone",
        widget=forms.Textarea(attrs={"rows": 8, "placeholder": "Awa Koné, 07 00 00 00 01\nYao Kouassi, 05 00 00 00 02"}),
    )

    def clean_lines(self):
        lines = self.cleaned_data["lines"]
        if sum(1 for line in lines.splitlines() if line.strip()) > self.MAX_LINES:
            raise ValidationError(f"{self.MAX_LINES} lignes au plus par import : découpez votre liste.")
        return lines


class MemberInviteForm(forms.Form):
    role = forms.ChoiceField(label="Rôle", choices=EventMember.Role.choices)

    def __init__(self, *args, plan, can_name_coorganizers=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [
            (v, l)
            for v, l in EventMember.Role.choices
            if plan.allows_role(v) and (v != EventMember.Role.COORGANIZER or can_name_coorganizers)
        ]



class CustomCardUploadForm(forms.ModelForm):
    """Envoi du carton conçu par l'organisateur (image JPG ou PNG)."""

    MAX_BYTES = 10 * 1024 * 1024

    MAX_PIXELS = 40_000_000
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
        if width * height > self.MAX_PIXELS:
            # Une image très compressée peut peser peu et occuper des
            # centaines de Mo une fois décodée pour créer les cartons.
            raise ValidationError("Image trop grande : 40 mégapixels au maximum.")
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.plan.qr_codes:
            for name in ("qr_x", "qr_y", "qr_size"):
                del self.fields[name]
