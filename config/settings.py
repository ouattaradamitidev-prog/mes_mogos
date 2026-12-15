"""Réglages Django de Mes Môgôs.

Les valeurs sensibles viennent des variables d'environnement (voir .env.example).
En local, sans variables, le projet tourne sur SQLite avec des SMS affichés
dans la console.
"""

import os
import tempfile
from pathlib import Path

from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in ("1", "true", "yes", "on")


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
# Mode debug : par défaut seulement en local (SQLite, sans POSTGRES_DB).
# Avec PostgreSQL (production), il faut le demander : DJANGO_DEBUG=true.
# Oublier la variable ne met donc jamais la production en debug, et
# `check --deploy` (au démarrage du conteneur) refuse de démarrer s'il l'est.
DEBUG = env_bool("DJANGO_DEBUG", not env("POSTGRES_DB"))
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

PLATFORM_NAME = env("PLATFORM_NAME", "Mes Môgôs")
PLATFORM_DOMAIN = env("PLATFORM_DOMAIN", "mesmogos.ci")
# Le studio qui développe et édite la plateforme.
STUDIO_NAME = "ROOT STUDIO | IT"
# Adresse affichée dans « Conditions et données personnelles » pour exercer
# ses droits (vide : la page renvoie vers le studio).
CONTACT_EMAIL = env("CONTACT_EMAIL", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "events",
    "gallery",
]

# Politique de sécurité du contenu : deuxième barrière si un contenu
# s'affichait un jour sans échappement. Scripts du site seulement (et ceux de
# la page d'accueil sur cdn.jsdelivr.net), scripts intégrés uniquement avec le
# nonce de la page. Les médias de la galerie gardent leur propre politique.
# Pas de form-action : le paiement redirige vers le site de l'agrégateur.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, "https://cdn.jsdelivr.net"],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    # Image et vidéo de présentation de la page d'accueil, hébergées ailleurs
    # (à rapatrier dans static/ pour ne plus dépendre de ces hôtes).
    "img-src": [CSP.SELF, "data:", "blob:", "https://images.higgs.ai"],
    "media-src": [CSP.SELF, "blob:", "https://d8j0ntlcm91z4.cloudfront.net"],
    "font-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF],
    "worker-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "events.middleware.OldEventAddressMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.csp",
                "events.context_processors.platform",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL en production (variables POSTGRES_*), SQLite en local.
if env("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB"),
            "USER": env("POSTGRES_USER", "postgres"),
            "PASSWORD": env("POSTGRES_PASSWORD", ""),
            "HOST": env("POSTGRES_HOST", "localhost"),
            "PORT": env("POSTGRES_PORT", "5432"),
            # Connexion gardée d'une requête à l'autre (une par thread de
            # gunicorn, 12 au total) au lieu d'être rouverte à chaque page ;
            # vérifiée avant réutilisation si le serveur l'a coupée.
            "CONN_MAX_AGE": int(env("DB_CONN_MAX_AGE", "60")),
            "CONN_HEALTH_CHECKS": True,
            # Une requête bloquée plus de 30 s est arrêtée au lieu de garder
            # un thread et ses verrous. 0 = sans limite (migrations, voir
            # deploy/entrypoint.sh).
            "OPTIONS": {"options": f"-c statement_timeout={int(env('DB_STATEMENT_TIMEOUT_MS', '30000'))}"},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "events:dashboard"
LOGOUT_REDIRECT_URL = "home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "fr"
TIME_ZONE = "Africa/Abidjan"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Les médias ne sont JAMAIS servis directement : ils passent par des liens
# signés qui expirent (gallery.views.media_file). En production, brancher un
# stockage S3 (Cloudflare R2, Backblaze B2) via django-storages.
MEDIA_ROOT = BASE_DIR / "media_private"
MEDIA_URL = "/fichiers-prives/"  # jamais servi tel quel
# Durée de validité d'un lien (secondes). L'accès est revérifié à chaque
# fichier (invité connecté et confirmé) : un lien transmis à quelqu'un d'autre
# ne sert à rien. 6 heures laissent le temps de parcourir une grande galerie
# (les miniatures se chargent au fil du défilement, les vidéos au clic).
MEDIA_LINK_MAX_AGE = int(env("MEDIA_LINK_MAX_AGE", str(6 * 3600)))

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# SMS : "console" affiche le code dans le terminal. Remplacer par un vrai
# fournisseur dans accounts/sms.py.
SMS_BACKEND = env("SMS_BACKEND", "console")
OTP_TTL_SECONDS = 600
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60
# Limites d'envoi des codes (SMS et e-mails), contre les robots qui font
# envoyer des milliers de SMS facturés. Voir accounts/limits.py.
OTP_MAX_PER_NUMBER_HOUR = int(env("OTP_MAX_PER_NUMBER_HOUR", "5"))
OTP_MAX_PER_NUMBER_DAY = int(env("OTP_MAX_PER_NUMBER_DAY", "10"))
# Par adresse IP. Les opérateurs mobiles partagent souvent une même IP entre
# beaucoup d'abonnés : ne pas descendre trop bas.
OTP_MAX_PER_IP_HOUR = int(env("OTP_MAX_PER_IP_HOUR", "30"))
OTP_MAX_PER_IP_DAY = int(env("OTP_MAX_PER_IP_DAY", "100"))
# Plafond de codes envoyés par SMS sur toute la plateforme en 24 heures
# (coupe-circuit budgétaire).
SMS_CODES_DAILY_MAX = int(env("SMS_CODES_DAILY_MAX", "3000"))
# Plafond à part pour les codes des invités (lien commun, formules avec SMS) :
# les invités d'un grand mariage n'épuisent pas celui des connexions.
GUEST_SMS_CODES_DAILY_MAX = int(env("GUEST_SMS_CODES_DAILY_MAX", "3000"))
# Codes faux tolérés par numéro en 24 heures avant blocage.
OTP_MAX_FAILURES_PER_DAY = int(env("OTP_MAX_FAILURES_PER_DAY", "10"))
# Connexion à l'administration (mot de passe) : échecs tolérés par fenêtre.
ADMIN_LOGIN_WINDOW_MINUTES = 15
ADMIN_LOGIN_MAX_PER_IP = 5
ADMIN_LOGIN_MAX_PER_ACCOUNT = 10
# Comptes sans connexion depuis ce nombre de mois et sans événement en cours :
# anonymisés par purge_expired. 0 = désactivé. Durée à fixer avec la
# déclaration ARTCI.
ACCOUNT_INACTIVE_MONTHS = int(env("ACCOUNT_INACTIVE_MONTHS", "0"))
# Événements sans galerie conservée (events/retention.py) : archivés et
# invités anonymisés N mois après la dernière cérémonie, ou après la
# création si aucune cérémonie n'est datée.
EVENT_RETENTION_MONTHS = int(env("EVENT_RETENTION_MONTHS", "3"))
UNDATED_EVENT_RETENTION_MONTHS = int(env("UNDATED_EVENT_RETENTION_MONTHS", "12"))
# Nombre de proxys de confiance devant Django (nginx = 1) : sert à lire la
# vraie adresse IP dans X-Forwarded-For. 0 = utiliser REMOTE_ADDR.
TRUSTED_PROXY_COUNT = int(env("TRUSTED_PROXY_COUNT", "0"))

# E-mails (récupération du compte, notifications). En local, ils s'affichent
# dans le terminal. En production : un serveur SMTP (fournisseur à choisir),
# configuré par les variables EMAIL_*.
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", f"{PLATFORM_NAME} <no-reply@{PLATFORM_DOMAIN}>")

# Paiement : agrégateur ivoirien (CinetPay, PayDunya, Hub2). "fake" valide le
# paiement immédiatement, pour le développement uniquement.
PAYMENT_BACKEND = env("PAYMENT_BACKEND", "fake")

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

# Destinataires des alertes d'erreur : adresses séparées par des virgules
# (« Nom <adresse> » est aussi accepté).
ADMINS = [item.strip() for item in env("DJANGO_ADMINS", "").split(",") if "@" in item]
SERVER_EMAIL = env("SERVER_EMAIL", DEFAULT_FROM_EMAIL)
EMAIL_SUBJECT_PREFIX = f"[{PLATFORM_NAME}] "

# Erreurs serveur (500) et alertes de l'application (paiement en double à
# rembourser, plafond de SMS atteint…) : dans les logs, et par e-mail à
# ADMINS en production.
# « default » : en mémoire, propre à chaque processus gunicorn.
# « cards » : cartons déjà dessinés, sur disque et partagés par les
# processus (sinon la page, l'image et le PDF d'un même invité pouvaient être
# dessinés une fois par processus). 100 à 150 Ko chacun : environ 200 Mo au
# plus ; les plus anciens sont effacés au-delà. Dossier à part, jamais
# servi : CARD_CACHE_DIR.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "default"},
    "cards": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": env("CARD_CACHE_DIR", os.path.join(tempfile.gettempdir(), "mesmogos-cartons")),
        "OPTIONS": {"MAX_ENTRIES": 1500},
    },
}

# Codes et données personnelles masqués dans les rapports d'erreur (config/reporting.py).
DEFAULT_EXCEPTION_REPORTER_FILTER = "config.reporting.PersonalDataReporterFilter"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"require_debug_false": {"()": "django.utils.log.RequireDebugFalse"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
        "mail_admins": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "django.utils.log.AdminEmailHandler",
        },
    },
    "loggers": {
        "mesmogos": {"handlers": ["console", "mail_admins"], "level": "INFO"},
        "django.request": {"handlers": ["console", "mail_admins"], "level": "ERROR", "propagate": False},
    },
}
