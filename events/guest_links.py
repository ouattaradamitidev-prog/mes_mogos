"""Liens personnels des invités : le lien est la clé, sans compte ni code.

Chaque lien est lié au premier téléphone qui l'ouvre. Ce téléphone garde un
cookie aléatoire (DEVICE_COOKIE) ; l'invité ne garde que son empreinte.
Un autre téléphone qui ouvre le même lien (lien transféré) est refusé.

La liaison ne se fait que lorsque l'invité appuie sur « Ouvrir mon
invitation » (requête POST) : WhatsApp ouvre lui-même chaque lien envoyé
pour en fabriquer l'aperçu, et cette visite ne doit pas prendre la place
du téléphone de l'invité.
"""

import hashlib
import re
import secrets
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.utils import timezone

from .models import Guest, JoinFailure

DEVICE_COOKIE = "mm_appareil"
DEVICE_COOKIE_AGE = 400 * 24 * 3600  # le plus long que les navigateurs gardent
_DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")


def device_id(request):
    value = request.COOKIES.get(DEVICE_COOKIE, "")
    return value if _DEVICE_RE.match(value) else None


def device_hash(value):
    return hashlib.sha256(f"mesmogos.appareil:{value}".encode()).hexdigest()


def is_bound_here(request, guest):
    value = device_id(request)
    return bool(value and guest.device_hash and secrets.compare_digest(guest.device_hash, device_hash(value)))


def bind(request, response, guest, force=False):
    """Lie le lien à ce téléphone s'il ne l'est à aucun. Renvoie True si le
    lien est (désormais) lié à ce téléphone. Mise à jour conditionnelle : si
    deux téléphones l'ouvrent au même instant, un seul l'emporte.

    force=True (numéro prouvé par un code SMS) déplace le carton sur ce
    téléphone ou ce navigateur, même s'il était ouvert ailleurs."""
    value = device_id(request)
    if value is None:
        value = secrets.token_urlsafe(32)
        response.set_cookie(
            DEVICE_COOKIE,
            value,
            max_age=DEVICE_COOKIE_AGE,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
    digest = device_hash(value)
    target = Guest.objects.filter(pk=guest.pk)
    if not force:
        target = target.filter(device_hash="")
    won = target.update(device_hash=digest, opened_at=timezone.now())
    if won:
        guest.device_hash = digest
        return True
    guest.refresh_from_db(fields=["device_hash", "opened_at"])
    return secrets.compare_digest(guest.device_hash, digest)


def guest_on_this_device(request, event):
    """L'invité de cet événement dont le lien est lié à ce téléphone, ou None."""
    value = device_id(request)
    if value is None:
        return None
    return Guest.objects.filter(event=event, device_hash=device_hash(value)).first()


# --- Lien commun : essais refusés -----------------------------------------

# Numéros refusés (absent de la liste, carton déjà pris) acceptés par heure,
# pour un même événement et une même adresse IP. Un invité se trompe
# rarement ; beaucoup d'essais viennent de quelqu'un qui teste des numéros
# pour savoir qui est invité. Les essais réussis ne comptent pas, et la
# limite est propre à chaque événement : des invités qui partagent une
# adresse IP (réseau mobile, wifi de la salle) ne se gênent pas entre eux.
JOIN_FAILURES_PER_HOUR = settings.JOIN_FAILURES_PER_HOUR
JOIN_BLOCKED = "Trop d'essais avec des numéros refusés. Réessayez dans une heure."


def join_blocked(event, ip):
    if not ip:
        return False
    since = timezone.now() - timedelta(hours=1)
    return (
        JoinFailure.objects.filter(event=event, ip=ip, created_at__gte=since).count() >= JOIN_FAILURES_PER_HOUR
    )


def record_join_failure(event, ip):
    JoinFailure.objects.create(event=event, ip=ip)


# --- Messages WhatsApp préparés pour l'organisateur ------------------------

MESSAGES = {
    "invitation": "Invitation",
    "rappel": "Rappel",
    "photos": "Photos",
}


def message_text(kind, guest, url):
    event = guest.event
    first = guest.name.split()[0] if guest.name else ""
    hello = f"Bonjour {first}," if first else "Bonjour,"
    if kind == "rappel":
        return f"{hello} rappel : {event.title}. Votre {event.vocabulary['card'].lower()} : {url}"
    if kind == "photos":
        return f"{hello} les photos de {event.title} sont en ligne : {url}"
    verb = event.vocabulary["invite_verb"]
    return (
        f"{hello} {verb[0].lower()}{verb[1:]} : {event.title}. "
        f"Votre invitation personnelle (ne la transférez pas, elle ne s'ouvre que sur un seul téléphone) : {url}"
    )


def share_text(event, url):
    verb = event.vocabulary["invite_verb"]
    return (
        f"{verb} : {event.title}. Ouvrez ce lien et entrez votre numéro de téléphone "
        f"pour recevoir votre {event.vocabulary['card'].lower()} : {url}"
    )


def whatsapp_url(guest, text):
    """Lien wa.me : vers le numéro de l'invité s'il est connu, sinon WhatsApp
    demande à l'organisateur de choisir le contact."""
    digits = re.sub(r"\D", "", guest.phone or "")
    return f"https://wa.me/{digits}?text={quote(text)}" if digits else f"https://wa.me/?text={quote(text)}"
