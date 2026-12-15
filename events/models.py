import logging
import secrets
from datetime import timedelta
import uuid

from django.conf import settings
from django.core import signing
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

QR_SALT = "mesmogos.guest-qr"

# Adresses qui ne peuvent pas servir d'adresse d'événement.
# Premiers segments des adresses fixes du site (config/urls.py) : un événement
# qui en prendrait un serait masqué par la page du site. Vérifié par un test.
RESERVED_SLUGS = {
    "admin", "api", "compte", "conditions", "equipe-root", "e", "hors-ligne", "i", "m", "media", "static", "tableau",
}


def new_link_token():
    return secrets.token_urlsafe(16)


class EventType(models.TextChoices):
    WEDDING = "mariage", "Mariage"
    BIRTHDAY = "anniversaire", "Anniversaire"
    BAPTISM = "bapteme", "Baptême, communion"
    FUNERAL = "funerailles", "Funérailles"
    OTHER = "autre", "Autre"


# Cérémonies proposées par défaut à la création, par type d'événement.
DEFAULT_CEREMONIES = {
    EventType.WEDDING: ["Dot", "Mariage civil", "Mariage religieux", "Réception"],
    EventType.BIRTHDAY: ["Fête"],
    EventType.BAPTISM: ["Cérémonie religieuse", "Réception"],
    EventType.FUNERAL: ["Veillée", "Levée du corps", "Inhumation", "Retrait de deuil"],
    EventType.OTHER: ["Événement"],
}

# Vocabulaire par type : on ne présente pas des funérailles comme une fête.
VOCABULARY = {
    EventType.FUNERAL: {
        "invite_verb": "Vous êtes convié(e)",
        "rsvp": "Confirmer ma présence",
        "card": "Faire-part",
        "countdown": "",
    },
}
DEFAULT_VOCABULARY = {
    "invite_verb": "Vous êtes invité(e)",
    "rsvp": "Je confirme ma venue",
    "card": "Carton d'invitation",
    "countdown": "Plus que",
}


class Plan(models.Model):
    code = models.SlugField(unique=True)
    name = models.CharField("nom", max_length=50)
    price = models.PositiveIntegerField("prix (FCFA)", default=0)
    max_guests = models.PositiveIntegerField("invités max", null=True, blank=True, help_text="Vide = illimité")
    max_ceremonies = models.PositiveSmallIntegerField("cérémonies max", null=True, blank=True)
    qr_codes = models.BooleanField("QR codes et contrôle à l'entrée", default=False)
    gallery = models.BooleanField("galerie photo", default=False)
    video = models.BooleanField("vidéos", default=False)
    storage_gb = models.PositiveSmallIntegerField("stockage (Go)", default=0)
    retention_months = models.PositiveSmallIntegerField("conservation (mois)", default=0)
    sms_reminders = models.BooleanField("rappels SMS", default=False)
    custom_slug = models.BooleanField("adresse personnalisée", default=False)
    hide_branding = models.BooleanField("sans mention de la plateforme", default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]
        verbose_name = "formule"

    def __str__(self):
        return self.name

    @classmethod
    def free(cls):
        return cls.objects.get(code="decouverte")

    def allows_role(self, role):
        """Rôles d'équipe ouverts par la formule : un photographe n'a rien à
        faire sans galerie, un contrôleur rien sans QR codes."""
        if role == "photographe":
            return self.gallery
        if role == "controleur":
            return self.qr_codes
        return True


class CardTemplate(models.Model):
    name = models.CharField("nom", max_length=80)
    event_type = models.CharField("type d'événement", max_length=20, choices=EventType.choices)
    style = models.SlugField(
        "style", help_text="Clé de mise en page utilisée par events/cards.py (chic, pagne, festif, sobre…)"
    )
    background = models.CharField("couleur de fond", max_length=7, default="#FFFFFF")
    ink = models.CharField("couleur du texte", max_length=7, default="#222222")
    accent = models.CharField("couleur d'accent", max_length=7, default="#B8860B")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["event_type", "name"]
        verbose_name = "modèle de carton"

    def __str__(self):
        return f"{self.name} ({self.get_event_type_display()})"


def custom_card_upload_to(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "png"
    return f"events/{instance.pk or 'new'}/carton/{uuid.uuid4().hex}.{ext}"


def percent(default, minimum=0.0, maximum=100.0):
    return models.FloatField(default=default, validators=[MinValueValidator(minimum), MaxValueValidator(maximum)])


class Event(models.Model):
    class Status(models.TextChoices):
        DRAFT = "brouillon", "Brouillon"
        PUBLISHED = "publie", "Publié"
        ARCHIVED = "archive", "Archivé"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_events")
    event_type = models.CharField("type", max_length=20, choices=EventType.choices)
    title = models.CharField("titre", max_length=150)
    slug = models.SlugField("adresse", max_length=80, unique=True)
    message = models.TextField("mot des organisateurs", blank=True)
    cover = models.ImageField("photo de couverture", upload_to="covers/", blank=True)
    primary_color = models.CharField("couleur principale", max_length=7, default="#7A1F3D")
    secondary_color = models.CharField("couleur secondaire", max_length=7, default="#F4E9D8")
    card_template = models.ForeignKey(CardTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    # Carton conçu par l'organisateur (image). S'il existe, il remplace le
    # modèle : le QR code et le nom de chaque invité y sont posés au
    # téléchargement. Positions en % de la largeur / hauteur de l'image.
    custom_card = models.ImageField("mon carton", upload_to=custom_card_upload_to, blank=True)
    qr_x = percent(50)  # centre du QR code
    qr_y = percent(80)
    qr_size = percent(22, 8, 60)  # côté du QR code, en % de la largeur
    print_guest_name = models.BooleanField("écrire le nom de l'invité sur le carton", default=True)
    name_x = percent(50)
    name_y = percent(60)
    name_size = percent(4.5, 1.5, 15)  # hauteur du texte, en % de la largeur
    name_color = models.CharField("couleur du nom", max_length=7, default="#222222")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="events")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    # Lien commun (/e/<share_token>/) que l'organisateur partage sur WhatsApp
    # à tous ses invités : chacun y entre son numéro, et seuls les numéros de
    # la liste reçoivent leur carton.
    share_token = models.CharField(max_length=32, unique=True, default=new_link_token)
    menu_options = models.CharField(
        "choix de menu", max_length=255, blank=True, help_text="Séparés par des virgules. Vide = pas de choix."
    )
    MAX_COMPANIONS = 10  # au-delà, la liste de choix de la réponse devient énorme
    max_companions = models.PositiveSmallIntegerField(
        "accompagnants max par invité", default=2, validators=[MaxValueValidator(MAX_COMPANIONS)]
    )
    gallery_enabled = models.BooleanField("galerie activée", default=True)
    gallery_published_at = models.DateTimeField(null=True, blank=True)
    # Première publication : point de départ de la conservation et seul
    # moment où les invités sont prévenus par SMS. Dépublier puis republier
    # ne la change pas (ni nouvel envoi de SMS, ni conservation prolongée).
    gallery_first_published_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "événement"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("events:public", args=[self.slug])

    @property
    def is_funeral(self):
        return self.event_type == EventType.FUNERAL

    @property
    def vocabulary(self):
        return {**DEFAULT_VOCABULARY, **VOCABULARY.get(self.event_type, {})}

    @property
    def menu_choices(self):
        return [m.strip() for m in self.menu_options.split(",") if m.strip()]

    # La liste peut dépasser le nombre de places (tout le monde ne vient pas),
    # mais pas sans limite : deux fois les invités de la formule.
    GUEST_LIST_FACTOR = 2

    def guest_list_cap(self):
        """Nombre maximal de lignes dans la liste d'invités (None = illimité)."""
        return self.plan.max_guests * self.GUEST_LIST_FACTOR if self.plan.max_guests else None

    def guest_list_full(self, adding=1):
        cap = self.guest_list_cap()
        return cap is not None and self.guests.count() + adding > cap

    @property
    def gallery_published(self):
        return self.gallery_published_at is not None

    @property
    def first_ceremony(self):
        return self.ceremonies.order_by("date", "time", "order").first()

    @property
    def replies_closed(self):
        """Vrai à partir du jour de la première cérémonie datée : un invité ne
        peut plus changer sa réponse le jour J (ni après être entré, ni après
        la fête). L'organisateur peut toujours modifier un invité lui-même."""
        first = self.ceremonies.exclude(date=None).aggregate(d=models.Min("date"))["d"]
        return first is not None and first <= timezone.localdate()

    def confirmed_headcount(self):
        """Total de personnes attendues : invités confirmés + accompagnants."""
        agg = self.guests.filter(status=Guest.Status.CONFIRMED).aggregate(
            n=models.Count("id"), c=models.Sum("companions")
        )
        return (agg["n"] or 0) + (agg["c"] or 0)

    def exceeds_guest_limit(self, guest, seats):
        """Vrai si confirmer `guest` avec `seats` places (lui + accompagnants)
        dépasse la limite de la formule. Les places que cet invité occupe
        déjà (relues en base) ne sont pas comptées deux fois. À appeler
        après lock_event() pour éviter que deux réponses simultanées
        passent toutes les deux."""
        limit = self.plan.max_guests
        if limit is None:
            return False
        already = 0
        if guest is not None and guest.pk:
            current = Guest.objects.filter(pk=guest.pk, status=Guest.Status.CONFIRMED).values("companions").first()
            if current:
                already = 1 + current["companions"]
        return self.confirmed_headcount() - already + seats > limit

    def guest_limit_reached(self):
        limit = self.plan.max_guests
        return limit is not None and self.confirmed_headcount() >= limit

    @staticmethod
    def slug_taken(slug, exclude_event=None):
        """Adresse prise par un autre événement, actuelle ou ancienne (une
        ancienne adresse redirige vers son événement, voir EventSlugAlias)."""
        events = Event.objects.filter(slug=slug)
        aliases = EventSlugAlias.objects.filter(slug=slug)
        if exclude_event is not None:
            events = events.exclude(pk=exclude_event.pk)
            aliases = aliases.exclude(event=exclude_event)
        return events.exists() or aliases.exists()

    def change_slug(self, new_slug):
        """Change l'adresse et garde l'ancienne comme redirection : les liens
        déjà envoyés par SMS restent valables. À appeler avant save()."""
        old = Event.objects.filter(pk=self.pk).values_list("slug", flat=True).first()
        self.slug = new_slug
        if old and old != new_slug:
            EventSlugAlias.objects.filter(event=self, slug=new_slug).delete()  # retour à une ancienne adresse
            EventSlugAlias.objects.get_or_create(slug=old, defaults={"event": self})

    @staticmethod
    def unique_slug(base):
        root = slugify(base)[:70] or "evenement"
        if root in RESERVED_SLUGS:
            root = f"{root}-evenement"
        slug, n = root, 2
        while Event.slug_taken(slug):
            slug = f"{root}-{n}"
            n += 1
        return slug


class EventSlugAlias(models.Model):
    """Ancienne adresse d'un événement, redirigée vers l'actuelle
    (events.middleware.OldEventAddressMiddleware). Une ancienne adresse
    reste à son événement : un autre ne peut pas la reprendre."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="slug_aliases")
    slug = models.SlugField(max_length=80, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "ancienne adresse"
        verbose_name_plural = "anciennes adresses"

    def __str__(self):
        return f"{self.slug} -> {self.event.slug}"


class EventMember(models.Model):
    class Role(models.TextChoices):
        COORGANIZER = "coorganisateur", "Co-organisateur"
        PHOTOGRAPHER = "photographe", "Photographe"
        CONTROLLER = "controleur", "Contrôleur d'entrée"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "user", "role"], name="member_unique_role")]
        verbose_name = "membre"

    def __str__(self):
        return f"{self.user} — {self.get_role_display()} ({self.event})"


# Jetons de taille fixe, sous la limite de leur colonne (40). Les valeurs par
# défaut de secrets (64 et 43 caractères) dépassaient : PostgreSQL refusait
# l'enregistrement, SQLite (tests locaux) ne vérifie pas les longueurs.
def new_invite_token():
    return secrets.token_urlsafe(24)  # 32 caractères, 192 bits


def new_payment_reference():
    return secrets.token_hex(16)  # 32 caractères, 128 bits


class MemberInvite(models.Model):
    """Lien d'invitation pour un co-organisateur, un photographe ou un
    contrôleur. Le lien est à usage unique."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="member_invites")
    role = models.CharField(max_length=20, choices=EventMember.Role.choices)
    token = models.CharField(max_length=40, unique=True, default=new_invite_token)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    used_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    used_at = models.DateTimeField(null=True, blank=True)

    # Un lien transféré par erreur ou retrouvé des mois plus tard ne doit
    # plus ouvrir l'accès à la liste des invités.
    VALID_DAYS = 7

    def get_absolute_url(self):
        return reverse("events:accept_invite", args=[self.token])

    @property
    def expires_at(self):
        return self.created_at + timedelta(days=self.VALID_DAYS)

    @property
    def expired(self):
        return timezone.now() > self.expires_at


class Ceremony(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="ceremonies")
    name = models.CharField("nom", max_length=100)
    date = models.DateField("date", null=True, blank=True)
    time = models.TimeField("heure", null=True, blank=True)
    venue = models.CharField("lieu", max_length=200, blank=True)
    address = models.CharField("adresse", max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "date", "time"]
        verbose_name = "cérémonie"

    def __str__(self):
        return self.name

    @property
    def maps_url(self):
        if self.latitude is not None and self.longitude is not None:
            return f"https://www.google.com/maps/search/?api=1&query={self.latitude},{self.longitude}"
        if self.venue or self.address:
            from urllib.parse import quote

            return f"https://www.google.com/maps/search/?api=1&query={quote(f'{self.venue} {self.address}'.strip())}"
        return ""


def new_qr_token():
    return secrets.token_urlsafe(12)


class Guest(models.Model):
    class Status(models.TextChoices):
        PENDING = "attente", "En attente"
        CONFIRMED = "confirme", "Confirmé"
        DECLINED = "refuse", "Refusé"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="guests")
    name = models.CharField("nom", max_length=150)
    # Facultatif : sans numéro, l'invité reçoit son lien par WhatsApp de la
    # main de l'organisateur, mais aucun SMS (rappel, photos).
    phone = models.CharField("téléphone", max_length=20, blank=True)
    companions = models.PositiveSmallIntegerField("accompagnants", default=0)
    menu = models.CharField("menu", max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    qr_token = models.CharField(max_length=32, unique=True, default=new_qr_token)
    # Lien personnel (/i/<link_token>/) : il sert de clé, sans compte. Il est
    # lié au premier téléphone qui l'ouvre : device_hash est l'empreinte du
    # cookie de ce téléphone (jamais le cookie lui-même).
    link_token = models.CharField(max_length=32, unique=True, default=new_link_token)
    device_hash = models.CharField(max_length=64, blank=True)
    opened_at = models.DateTimeField("ouvert le", null=True, blank=True)
    # SMS « les photos sont en ligne » (formules avec SMS), une seule fois.
    gallery_notified_at = models.DateTimeField("prévenu des photos le", null=True, blank=True, editable=False)
    table = models.CharField("table", max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    ceremonies = models.ManyToManyField(Ceremony, through="GuestCeremony", related_name="guests")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "phone"], condition=~models.Q(phone=""), name="guest_unique_phone_per_event"
            )
        ]
        verbose_name = "invité"

    def __str__(self):
        return self.name

    @property
    def seats(self):
        return 1 + self.companions

    def get_absolute_url(self):
        return reverse("events:invitation", args=[self.link_token])

    def replace_link(self):
        """Nouveau lien et nouveau QR code : l'ancien lien, et le carton qui
        a pu circuler avec, ne valent plus rien."""
        self.link_token = new_link_token()
        self.qr_token = new_qr_token()
        self.device_hash = ""
        self.opened_at = None
        self.save(update_fields=["link_token", "qr_token", "device_hash", "opened_at"])

    def new_qr(self):
        """Nouveau QR code, même lien : le carton qui a pu rester ailleurs ne
        fait plus entrer personne."""
        self.qr_token = new_qr_token()
        self.save(update_fields=["qr_token"])

    def release_device(self):
        """Même lien, mais il pourra être ouvert sur un autre téléphone. Dans
        les formules avec QR code, nouveau QR code aussi : l'ancien
        téléphone (perdu, volé) ou une image du carton déjà téléchargée ne
        fait plus entrer."""
        self.device_hash = ""
        self.opened_at = None
        fields = ["device_hash", "opened_at"]
        if self.event.plan.qr_codes:
            self.qr_token = new_qr_token()
            fields.append("qr_token")
        self.save(update_fields=fields)

    @property
    def qr_payload(self):
        """Contenu du QR code : jeton aléatoire signé, jamais le nom ni le
        téléphone."""
        return signing.Signer(salt=QR_SALT).sign(self.qr_token)

    @staticmethod
    def token_from_payload(payload):
        try:
            return signing.Signer(salt=QR_SALT).unsign(payload.strip())
        except signing.BadSignature:
            return None


class JoinFailure(models.Model):
    """Numéro refusé sur le lien commun (absent de la liste, carton déjà
    pris). Limite les essais en série pour deviner qui est invité ; purgé
    après 7 jours (l'adresse IP est une donnée personnelle)."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="+")
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "numéro refusé sur le lien commun"


class GuestCeremony(models.Model):
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, related_name="ceremony_links")
    ceremony = models.ForeignKey(Ceremony, on_delete=models.CASCADE, related_name="guest_links")
    arrived_at = models.DateTimeField("arrivé le", null=True, blank=True)
    reminded_at = models.DateTimeField("rappel SMS envoyé le", null=True, blank=True, editable=False)
    scanned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["guest", "ceremony"], name="guest_ceremony_unique")]


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "attente", "En attente"
        PAID = "paye", "Payé"
        FAILED = "echec", "Échec"
        CANCELLED = "annule", "Annulé (remplacé par un nouveau paiement)"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="payments")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    payer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    amount = models.PositiveIntegerField("montant (FCFA)")
    method = models.CharField("moyen", max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reference = models.CharField("référence interne", max_length=40, unique=True, default=new_payment_reference)
    provider_reference = models.CharField("référence agrégateur", max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    refund_amount = models.PositiveIntegerField(
        "à rembourser (FCFA)", default=0, help_text="Somme payée en trop : à rendre à l'organisateur."
    )
    refunded_at = models.DateTimeField("remboursé le", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Un seul paiement en attente par événement, garanti par la base
            # elle-même (en plus du verrou de la vue pay) : index unique
            # partiel sous PostgreSQL.
            models.UniqueConstraint(
                fields=["event"], condition=models.Q(status="attente"), name="one_pending_payment_per_event"
            ),
        ]
        verbose_name = "paiement"

    @property
    def refund_pending(self):
        return self.refund_amount > 0 and self.refunded_at is None

    def mark_paid(self, provider_reference=""):
        """Enregistre l'argent reçu (même pour un paiement annulé : il a été
        payé quand même), active la formule si elle est supérieure, et
        calcule ce qui a été payé en trop."""
        with transaction.atomic():
            event = Event.objects.select_for_update().select_related("plan").get(pk=self.event_id)
            payment = Payment.objects.select_for_update().select_related("plan").get(pk=self.pk)
            if payment.status == self.Status.PAID:
                self.refresh_from_db()
                return
            payment.status = self.Status.PAID
            payment.paid_at = timezone.now()
            payment.provider_reference = provider_reference or payment.provider_reference
            # Un paiement confirmé tard pour une formule inférieure ne doit
            # pas faire perdre une formule supérieure déjà payée.
            if payment.plan.price > event.plan.price:
                event.plan = payment.plan
                event.save(update_fields=["plan"])
            # Tout ce qui dépasse le prix de la formule active est à rendre.
            others = event.payments.filter(status=self.Status.PAID).exclude(pk=payment.pk)
            totals = others.aggregate(paid=Sum("amount"), refunded=Sum("refund_amount"))
            net = (totals["paid"] or 0) - (totals["refunded"] or 0) + payment.amount
            excess = net - event.plan.price
            if excess > 0:
                payment.refund_amount = min(payment.amount, excess)
                logging.getLogger("mesmogos").error(
                    "Paiement en double %s (événement %s) : %s FCFA à rembourser",
                    payment.reference, event.pk, payment.refund_amount,
                )
            payment.save(update_fields=["status", "paid_at", "provider_reference", "refund_amount"])
        self.refresh_from_db()
