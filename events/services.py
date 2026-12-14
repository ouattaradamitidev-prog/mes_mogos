"""Logique métier partagée par les vues, les commandes et les tests."""

import logging

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from accounts.sms import send_sms

from .models import DEFAULT_CEREMONIES, Ceremony, Event, Guest, GuestCeremony, Plan

logger = logging.getLogger(__name__)


@transaction.atomic
def create_event(owner, data, plan=None):
    """Crée l'événement et ses cérémonies par défaut. `date`, `time` et
    `venue`, s'ils sont fournis, remplissent la première cérémonie."""
    data = dict(data)
    first = {k: data.pop(k) for k in ("date", "time", "venue") if k in data}
    event = Event(owner=owner, plan=plan or Plan.free(), **data)
    event.slug = Event.unique_slug(event.title)
    event.gallery_enabled = not event.is_funeral
    event.save()
    names = DEFAULT_CEREMONIES.get(event.event_type, ["Événement"])
    if event.plan.max_ceremonies:
        names = names[: event.plan.max_ceremonies]
    for i, name in enumerate(names):
        Ceremony.objects.create(event=event, name=name, order=i, **(first if i == 0 else {}))
    return event


GUEST_LIMIT_ERROR = "Le nombre maximum d'invités pour cet événement est atteint."


def lock_event(event):
    """Verrouille la ligne de l'événement jusqu'à la fin de la transaction.

    Toute écriture qui change le nombre de personnes confirmées passe par
    ce verrou : les réponses d'un même événement sont ainsi traitées
    l'une après l'autre, et la limite de la formule ne peut pas être
    dépassée par deux réponses simultanées. À appeler dans
    transaction.atomic()."""
    Event.objects.select_for_update().filter(pk=event.pk).exists()


def absolute(request, path):
    return request.build_absolute_uri(path) if request else f"https://{settings.PLATFORM_DOMAIN}{path}"


@transaction.atomic
def save_reply(guest, data):
    """Enregistre la réponse de l'invité (présence, accompagnants, menu).
    Renvoie un message d'erreur, ou None."""
    event = guest.event
    lock_event(event)
    guest = Guest.objects.select_for_update().get(pk=guest.pk)
    attending = data.get("attending", "oui") == "oui"
    companions = (data.get("companions") or 0) if attending else 0
    if attending and event.exceeds_guest_limit(guest, 1 + companions):
        return GUEST_LIMIT_ERROR
    guest.companions = companions
    guest.menu = data.get("menu", "") or ""
    guest.status = Guest.Status.CONFIRMED if attending else Guest.Status.DECLINED
    guest.save(update_fields=["companions", "menu", "status"])
    return None


def sends_sms(event):
    """Les formules avec rappels SMS préviennent aussi les invités par SMS ;
    les autres laissent l'organisateur leur écrire sur WhatsApp."""
    return event.plan.sms_reminders


def notify_gallery_published(request, event):
    """SMS « les photos sont en ligne », avec le lien personnel de chacun.
    Renvoie le nombre de SMS envoyés (0 si la formule n'en prévoit pas)."""
    if not sends_sms(event):
        return 0
    sent = 0
    for guest in event.guests.filter(status=Guest.Status.CONFIRMED).exclude(phone=""):
        url = absolute(request, reverse("events:guest_gallery", args=[guest.link_token]))
        try:
            send_sms(guest.phone, f"{event.title} : les photos sont en ligne ! {url}")
        except Exception:
            logger.exception("SMS galerie non envoyé (invité %s)", guest.pk)
            continue
        sent += 1
    return sent


def scan_result(guest, ceremony):
    """Résultat d'un scan, avec le code couleur du cahier des charges."""
    if guest is None or guest.event_id != ceremony.event_id:
        return {"result": "unknown", "color": "red", "title": "QR code inconnu"}
    base = {"name": guest.name, "seats": guest.seats, "table": guest.table}
    link = guest.ceremony_links.filter(ceremony=ceremony).first()
    if link is None:
        return {
            **base,
            "result": "wrong_ceremony",
            "color": "orange",
            "title": "Pas invité à cette cérémonie",
            "ceremonies": [c.name for c in guest.ceremonies.all()],
        }
    if link.arrived_at:
        return {
            **base,
            "result": "already",
            "color": "orange",
            "title": "QR code déjà scanné",
            "first_scan": link.arrived_at.isoformat(),
        }
    return {**base, "result": "ok", "color": "green", "title": "Bienvenue", "_link": link}
