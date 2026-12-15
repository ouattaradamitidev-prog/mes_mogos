import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

from .phone import normalize_phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, name="", password=None, **extra):
        user = self.model(phone=normalize_phone(phone), name=name, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, name="", password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(phone, name, password, **extra)

    def get_or_create_by_phone(self, phone, name=""):
        phone = normalize_phone(phone)
        user = self.filter(phone=phone).first()
        if user:
            if name and not user.name:
                user.name = name
                user.save(update_fields=["name"])
            return user, False
        return self.create_user(phone, name), True


class User(AbstractBaseUser, PermissionsMixin):
    """Un compte = un numéro de téléphone. Pas de mot de passe pour les
    utilisateurs ordinaires : ils se connectent par code SMS. Seule l'équipe
    (is_staff) a un mot de passe pour l'admin."""

    phone = models.CharField("téléphone", max_length=20, unique=True)
    name = models.CharField("nom", max_length=150, blank=True)
    email = models.EmailField("e-mail", blank=True)
    # Profil organisateur, demandé à la création du premier événement.
    company = models.CharField(
        "entreprise ou organisation", max_length=150, blank=True, help_text="Pour les organisateurs professionnels."
    )
    terms_accepted_at = models.DateTimeField("conditions acceptées le", null=True, blank=True)
    # Renseigné quand l'utilisateur a saisi le code reçu à cette adresse.
    # Seule une adresse confirmée permet de récupérer le compte.
    email_verified_at = models.DateTimeField("e-mail confirmé le", null=True, blank=True)
    # Augmenté pour fermer toutes les sessions ouvertes du compte (voir
    # end_other_sessions). Remplace le changement de mot de passe, qui joue ce
    # rôle dans Django mais n'existe pas ici.
    session_version = models.PositiveIntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        verbose_name = "utilisateur"

    def __str__(self):
        return self.name or self.phone

    def _get_session_auth_hash(self, secret=None):
        """Empreinte vérifiée par Django à chaque requête : une session dont
        l'empreinte ne correspond plus est fermée. Elle dépend du mot de passe
        (comme dans Django) et de session_version."""
        if not self.session_version:
            return super()._get_session_auth_hash(secret)  # sessions existantes inchangées
        from django.utils.crypto import salted_hmac

        return salted_hmac(
            "accounts.User.session_auth_hash", f"{self.password}:{self.session_version}", secret=secret, algorithm="sha256"
        ).hexdigest()

    def end_other_sessions(self, request=None):
        """Ferme toutes les sessions du compte, sur tous les appareils. Si
        `request` est donnée, la session en cours reste ouverte."""
        User.objects.filter(pk=self.pk).update(session_version=models.F("session_version") + 1)
        self.refresh_from_db(fields=["session_version"])
        if request is not None and request.user.is_authenticated and request.user.pk == self.pk:
            from django.contrib.auth import update_session_auth_hash

            update_session_auth_hash(request, self)

    @property
    def email_verified(self):
        return bool(self.email and self.email_verified_at)

    @property
    def organizer_profile_complete(self):
        from .validators import is_full_name

        return bool(self.terms_accepted_at and self.email and is_full_name(self.name))


class PhoneCode(models.Model):
    """Code à usage unique, stocké haché. Il est rattaché à un numéro et à un
    usage : un code de connexion ne peut pas servir à récupérer un compte,
    et inversement."""

    class Purpose(models.TextChoices):
        LOGIN = "connexion", "Connexion (SMS)"
        PHONE_CHANGE = "changement", "Changement de numéro (SMS au nouveau numéro)"
        RECOVERY = "recuperation", "Récupération du compte (e-mail)"
        EMAIL_VERIFY = "email", "Confirmation de l'adresse e-mail"
        DEVICE = "appareil", "Connexion depuis un nouvel appareil (e-mail)"
        GUEST = "invite", "Carton d'un invité, lien commun (SMS)"

    phone = models.CharField(max_length=20, db_index=True)
    purpose = models.CharField("usage", max_length=20, choices=Purpose.choices, default=Purpose.LOGIN)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)  # saisi avec succès, ou remplacé par un code plus récent
    verified = models.BooleanField(default=False)  # saisi avec succès
    # Adresse IP du demandeur : sert aux limites d'envoi (accounts/limits.py).
    # Supprimée avec le code au bout de quelques jours (purge_expired).
    ip = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    # Événement d'un code d'invité : plafond d'envoi par événement.
    event = models.ForeignKey("events.Event", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def issue(cls, phone, purpose=Purpose.LOGIN, ip=None, event=None):
        code = f"{secrets.randbelow(1_000_000):06d}"
        cls.objects.filter(phone=phone, purpose=purpose, used=False).update(used=True)
        cls.objects.create(phone=phone, purpose=purpose, code_hash=make_password(code), ip=ip, event=event)
        return code

    @classmethod
    def _same_lock(cls, purpose):
        """Usages comptés ensemble pour le blocage. Les codes des invités
        (lien commun) sont comptés à part : quelqu'un qui tape des codes faux
        pour le numéro d'un invité ne bloque pas la connexion d'un
        organisateur qui aurait ce numéro."""
        if purpose == cls.Purpose.GUEST:
            return models.Q(purpose=cls.Purpose.GUEST)
        return ~models.Q(purpose=cls.Purpose.GUEST)

    @classmethod
    def failures_today(cls, phone, purpose=Purpose.LOGIN):
        """Codes faux saisis pour ce numéro sur les dernières 24 heures, tous
        usages du même groupe confondus (un essai réussi n'est pas compté)."""
        since = timezone.now() - timedelta(days=1)
        agg = cls.objects.filter(cls._same_lock(purpose), phone=phone, created_at__gte=since).aggregate(
            tries=models.Sum("attempts"), ok=models.Count("id", filter=models.Q(verified=True))
        )
        return (agg["tries"] or 0) - (agg["ok"] or 0)

    @classmethod
    def locked(cls, phone, purpose=Purpose.LOGIN):
        """Vrai après OTP_MAX_FAILURES_PER_DAY codes faux en 24 heures : plus
        aucun code n'est envoyé ni accepté pour ce numéro jusqu'au lendemain.
        Empêche de deviner un code en en redemandant un chaque minute."""
        return cls.failures_today(phone, purpose) >= settings.OTP_MAX_FAILURES_PER_DAY

    @classmethod
    def last_sent_at(cls, phone, purpose=Purpose.LOGIN):
        last = cls.objects.filter(phone=phone, purpose=purpose).first()
        return last.created_at if last else None

    @classmethod
    def can_send(cls, phone, purpose=Purpose.LOGIN):
        """Faux si le dernier code de cet usage a moins de OTP_RESEND_SECONDS."""
        last = cls.last_sent_at(phone, purpose)
        return not last or last <= timezone.now() - timedelta(seconds=settings.OTP_RESEND_SECONDS)

    @classmethod
    def verify(cls, phone, code, purpose=Purpose.LOGIN):
        entry = cls.objects.filter(phone=phone, purpose=purpose, used=False).first()
        if not entry or cls.locked(phone, purpose):
            return False
        if entry.created_at < timezone.now() - timedelta(seconds=settings.OTP_TTL_SECONDS):
            return False
        if entry.attempts >= settings.OTP_MAX_ATTEMPTS:
            return False
        entry.attempts += 1
        if check_password(code.strip(), entry.code_hash):
            entry.used = entry.verified = True
            entry.save(update_fields=["attempts", "used", "verified"])
            return True
        entry.save(update_fields=["attempts"])
        return False


class LoginFailure(models.Model):
    """Mot de passe refusé (seule l'administration se connecte par mot de
    passe). Sert à bloquer les essais en série ; purgé après 7 jours, comme
    les codes, car l'adresse IP est une donnée personnelle."""

    ip = models.GenericIPAddressField(null=True, blank=True)
    username = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "échec de connexion"
        verbose_name_plural = "échecs de connexion"
