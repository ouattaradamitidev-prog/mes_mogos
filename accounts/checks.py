"""Alertes de configuration pour la production.

`python manage.py check --deploy` les affiche avec celles de Django. Elles
signalent les réglages de développement oubliés : SMS et e-mails affichés
dans la console au lieu d'être envoyés, paiement factice, adresse IP mal lue
derrière un proxy.
"""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

DEV_EMAIL_BACKENDS = {
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.locmem.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
    "django.core.mail.backends.filebased.EmailBackend",
}


@register(Tags.security, deploy=True)
def production_settings(app_configs, **kwargs):
    issues = []
    # Erreurs : `check --deploy` échoue et le conteneur ne démarre pas
    # (deploy/entrypoint.sh). Ces réglages exposeraient le site.
    if settings.DEBUG:
        issues.append(Error(
            "DEBUG est actif : les erreurs afficheraient publiquement le code et les réglages, et les "
            "cookies ne seraient plus réservés à HTTPS.",
            hint="Retirer DJANGO_DEBUG du .env du serveur, ou mettre DJANGO_DEBUG=false.",
            id="mesmogos.E001",
        ))
    if settings.SECRET_KEY.startswith("dev-only"):
        issues.append(Error(
            "DJANGO_SECRET_KEY n'est pas définie : la clé de développement, publique dans le code, "
            "signe les sessions, les QR codes et les liens des photos.",
            hint="Définir DJANGO_SECRET_KEY (longue valeur aléatoire).",
            id="mesmogos.E002",
        ))
    if settings.SMS_BACKEND in {"console", "memory"}:
        issues.append(Warning(
            f"SMS_BACKEND={settings.SMS_BACKEND} : les SMS (codes de connexion compris) ne sont pas envoyés.",
            hint="Brancher le fournisseur SMS dans accounts/sms.py et régler SMS_BACKEND.",
            id="mesmogos.W001",
        ))
    if settings.EMAIL_BACKEND in DEV_EMAIL_BACKENDS:
        issues.append(Warning(
            "Les e-mails ne sont pas envoyés (backend de développement) : confirmation d'adresse, "
            "récupération du compte et connexion depuis un nouvel appareil ne fonctionnent pas.",
            hint="Régler EMAIL_BACKEND et les variables EMAIL_* (voir .env.example).",
            id="mesmogos.W002",
        ))
    if settings.PAYMENT_BACKEND == "fake":
        issues.append(Warning(
            "PAYMENT_BACKEND=fake : le paiement factice est refusé quand DEBUG=false.",
            hint="Brancher l'agrégateur de paiement dans events/payments.py.",
            id="mesmogos.W003",
        ))
    if settings.TRUSTED_PROXY_COUNT == 0:
        issues.append(Warning(
            "TRUSTED_PROXY_COUNT=0 : derrière nginx, toutes les requêtes semblent venir de la même "
            "adresse IP et partagent la même limite d'envoi de codes.",
            hint="Mettre TRUSTED_PROXY_COUNT=1 derrière un proxy (nginx).",
            id="mesmogos.W004",
        ))
    if not settings.ADMINS:
        issues.append(Warning(
            "DJANGO_ADMINS est vide : les erreurs serveur et les alertes (paiement en double à "
            "rembourser, plafond de SMS atteint) ne sont envoyées à personne.",
            hint="Définir DJANGO_ADMINS=adresse@exemple (plusieurs séparées par des virgules).",
            id="mesmogos.W006",
        ))
    return issues
