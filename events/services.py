"""Logique métier partagée par les vues, les commandes et les tests."""

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from accounts.sms import send_sms

from .models import DEFAULT_CEREMONIES, Ceremony, Event, Guest, GuestCeremony, Plan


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
    ce verrou : les inscriptions d'un même événement sont ainsi traitées
    l'une après l'autre, et la limite de la formule ne peut pas être
    dépassée par deux inscriptions simultanées. À appeler dans
    transaction.atomic()."""
    Event.objects.select_for_update().filter(pk=event.pk).exists()


def absolute(request, path):
    return request.build_absolute_uri(path) if request else f"https://{settings.PLATFORM_DOMAIN}{path}"


@transaction.atomic
def register_guest(event, user, data):
    """Inscrit (ou met à jour) l'invité correspondant à cet utilisateur.

    En mode « sur liste », l'invité doit avoir été ajouté par l'organisateur :
    on rattache son inscription à la ligne existante. Renvoie (guest, erreur).
    """
    lock_event(event)
    guest = Guest.objects.select_for_update().filter(event=event, phone=user.phone).first()
    if guest is None and event.invite_mode == Event.InviteMode.LIST:
        return None, "Ce numéro n'est pas sur la liste des invités. Contactez l'organisateur."

    attending = data.get("attending", "oui") == "oui"
    companions = data.get("companions", 0) if attending else 0

    if attending and event.exceeds_guest_limit(guest, 1 + companions):
        return None, GUEST_LIMIT_ERROR

    if guest is None:
        guest = Guest(event=event, phone=user.phone)
    guest.user = user
    guest.name = data.get("name") or guest.name or user.name
    guest.companions = companions
    guest.menu = data.get("menu", "") or ""
    guest.status = Guest.Status.CONFIRMED if attending else Guest.Status.DECLINED
    guest.save()

    if not user.name and guest.name:
        user.name = guest.name
        user.save(update_fields=["name"])

    ceremonies = data.get("ceremonies")
    if ceremonies is not None and not guest.added_by_organizer:
        wanted = set(ceremonies)
        guest.ceremony_links.exclude(ceremony__in=wanted).filter(arrived_at__isnull=True).delete()
        for ceremony in wanted:
            GuestCeremony.objects.get_or_create(guest=guest, ceremony=ceremony)
    return guest, None


def notify_registration(request, guest):
    if guest.status != Guest.Status.CONFIRMED:
        return
    url = absolute(request, reverse("events:my_card", args=[guest.event.slug]))
    send_sms(
        guest.phone,
        f"{guest.event.title} : votre présence est confirmée. Votre carton : {url}",
    )


def notify_gallery_published(request, event):
    url = absolute(request, reverse("gallery:view", args=[event.slug]))
    for guest in event.guests.filter(status=Guest.Status.CONFIRMED):
        send_sms(guest.phone, f"{event.title} : les photos sont en ligne ! {url}")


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
