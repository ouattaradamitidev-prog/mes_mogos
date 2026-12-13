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

    phone = models.CharField(max_length=20, db_index=True)
    purpose = models.CharField("usage", max_length=20, choices=Purpose.choices, default=Purpose.LOGIN)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def issue(cls, phone, purpose=Purpose.LOGIN):
        code = f"{secrets.randbelow(1_000_000):06d}"
        cls.objects.filter(phone=phone, purpose=purpose, used=False).update(used=True)
        cls.objects.create(phone=phone, purpose=purpose, code_hash=make_password(code))
        return code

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
        if not entry:
            return False
        if entry.created_at < timezone.now() - timedelta(seconds=settings.OTP_TTL_SECONDS):
            return False
        if entry.attempts >= settings.OTP_MAX_ATTEMPTS:
            return False
        entry.attempts += 1
        if check_password(code.strip(), entry.code_hash):
            entry.used = True
            entry.save(update_fields=["attempts", "used"])
            return True
        entry.save(update_fields=["attempts"])
        return False
