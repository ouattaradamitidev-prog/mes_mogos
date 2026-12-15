"""Contrôle à l'entrée.

La page de scan télécharge la liste des invités avant l'événement et la garde
sur le téléphone (localStorage) : le scan marche même sans réseau. Les arrivées
enregistrées hors ligne sont envoyées au serveur dès que le réseau revient
(scan_sync), qui fait foi en cas de conflit.
"""

import hashlib
import json
import logging
from datetime import time, timedelta

from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.templatetags.static import static
from django.urls import reverse
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from .models import Ceremony, Guest, GuestCeremony
from .permissions import SCAN, get_event_for_role
from .services import scan_result

logger = logging.getLogger("mesmogos")


def _scan_event(request, slug):
    """Événement dont la formule inclut les QR codes, sinon 404."""
    event = get_event_for_role(request, slug, SCAN)
    if not event.plan.qr_codes:
        raise Http404("Contrôle à l'entrée non inclus dans la formule.")
    return event


def default_ceremony(ceremonies, now=None):
    """Cérémonie choisie d'office à l'ouverture du scan : celle du jour (s'il
    y en a plusieurs, la dernière commencée, sinon la première de la
    journée), sinon la prochaine à venir, sinon la première. Un contrôleur
    qui oublie de la changer ne voit pas tous les invités en « Pas invité à
    cette cérémonie »."""
    now = timezone.localtime(now)
    today, clock = now.date(), now.time()
    dated = sorted((c for c in ceremonies if c.date), key=lambda c: (c.date, c.time or time.min))
    todays = [c for c in dated if c.date == today]
    if todays:
        started = [c for c in todays if c.time and c.time <= clock]
        return started[-1] if started else todays[0]
    upcoming = [c for c in dated if c.date > today]
    if upcoming:
        return upcoming[0]
    return ceremonies[0] if ceremonies else None


@login_required
def scan_page(request, slug):
    event = get_event_for_role(request, slug, SCAN)
    if not event.plan.qr_codes:
        return render(request, "events/scan_unavailable.html", {"event": event})
    ceremonies = list(event.ceremonies.all())
    selected = default_ceremony(ceremonies)
    return render(
        request,
        "events/scan.html",
        {"event": event, "ceremonies": ceremonies, "selected": selected.pk if selected else None},
    )


# Fichiers gardés sur le téléphone par le service worker pour que la page de
# scan s'ouvre sans réseau.
SCAN_ASSETS = [
    "css/app.css",
    "js/scan.js",
    "vendor/jsqr-1.4.0.js",
    "vendor/htmx-2.0.4.min.js",
    "landing/fonts/archivo.woff2",
    "landing/fonts/playfair.woff2",
    "scan.webmanifest",
]


def _assets_version():
    """Empreinte du contenu des fichiers : quand l'un change, le service
    worker change aussi et le téléphone télécharge la nouvelle version."""
    digest = hashlib.sha256()
    for path in SCAN_ASSETS:
        found = finders.find(path)
        if not found and staticfiles_storage.exists(path):
            found = staticfiles_storage.path(path)
        if found:
            with open(found, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:12]


@login_required
def scan_service_worker(request, slug):
    """Service worker de la page de scan. Servi sous /tableau/<slug>/scan/
    pour que sa portée couvre la page de scan de cet événement."""
    event = _scan_event(request, slug)
    response = render(
        request,
        "events/scan_sw.js",
        {
            # Valeurs déjà encodées en JSON (chaînes et liste JavaScript valides).
            "cache_name": json.dumps(f"mesmogos-scan-{event.slug}-{_assets_version()}"),
            "cache_prefix": json.dumps(f"mesmogos-scan-{event.slug}-"),
            "page_url": json.dumps(reverse("events:scan", args=[event.slug])),
            "assets": json.dumps([static(path) for path in SCAN_ASSETS]),
        },
        content_type="application/javascript; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache"
    return response


@login_required
def scan_data(request, slug):
    """Liste des invités pour le mode hors ligne. Ne contient que ce qu'il
    faut pour accueillir : nom, places, table, cérémonies, arrivées."""
    event = _scan_event(request, slug)
    guests = {}
    links = GuestCeremony.objects.filter(guest__event=event, guest__status=Guest.Status.CONFIRMED).select_related("guest")
    for link in links:
        g = link.guest
        entry = guests.setdefault(
            g.qr_token, {"name": g.name, "seats": g.seats, "table": g.table, "ceremonies": {}}
        )
        entry["ceremonies"][str(link.ceremony_id)] = link.arrived_at.isoformat() if link.arrived_at else None
    return JsonResponse(
        {
            "event": event.slug,
            "generated_at": timezone.now().isoformat(),
            "ceremonies": {str(c.pk): c.name for c in event.ceremonies.all()},
            "guests": guests,
        }
    )


def _token(item):
    """Jeton de l'invité : lu dans un QR code signé, ou choisi par le
    contrôleur dans la liste (recherche par nom : téléphone déchargé,
    carton oublié, QR code illisible ou périmé)."""
    token = item.get("token")
    if isinstance(token, str) and token:
        return token
    payload = item.get("payload")
    return Guest.token_from_payload(payload) if isinstance(payload, str) and payload else None


def _check(request, event, token, ceremony, scanned_at=None):
    guest = Guest.objects.filter(event=event, qr_token=token, status=Guest.Status.CONFIRMED).first() if token else None
    result = scan_result(guest, ceremony)
    link = result.pop("_link", None)
    if link is not None:
        # Mise à jour conditionnelle : si deux contrôleurs scannent le même
        # carton au même instant, un seul obtient « Bienvenue ».
        claimed = GuestCeremony.objects.filter(pk=link.pk, arrived_at__isnull=True).update(
            arrived_at=scanned_at or timezone.now(), scanned_by=request.user
        )
        if not claimed:
            result = scan_result(guest, ceremony)
            result.pop("_link", None)
    return result


@login_required
@require_POST
def scan_check(request, slug):
    event = _scan_event(request, slug)
    try:
        body = json.loads(request.body)
        ceremony = get_object_or_404(Ceremony, pk=int(body["ceremony"]), event=event)
    except (ValueError, KeyError, TypeError):
        return HttpResponseBadRequest()
    return JsonResponse(_check(request, event, _token(body), ceremony))


# Marge pour l'horloge d'un téléphone un peu en avance.
CLOCK_TOLERANCE = timedelta(minutes=5)


def _plausible_scan_time(value, event, now):
    """Heure d'un scan fait hors ligne, donnée par le téléphone. Un téléphone
    mal réglé peut envoyer 2019 ou 2030 : hors de la période possible (de la
    création de l'événement à maintenant), on retient l'heure de réception."""
    try:
        scanned_at = parse_datetime(value or "")
    except (TypeError, ValueError):
        scanned_at = None
    if scanned_at is None or timezone.is_naive(scanned_at):
        return now
    if not (event.created_at <= scanned_at <= now + CLOCK_TOLERANCE):
        return now
    return min(scanned_at, now)


@login_required
@require_POST
def scan_sync(request, slug):
    """Reçoit les scans faits hors ligne : [{payload, ceremony, scanned_at}]."""
    event = _scan_event(request, slug)
    try:
        items = json.loads(request.body)["scans"][:2000]
    except (ValueError, KeyError, TypeError):
        return HttpResponseBadRequest()
    ceremonies = {c.pk: c for c in event.ceremonies.all()}
    now = timezone.now()
    synced, conflicts = 0, []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            ceremony = ceremonies[int(item["ceremony"])]
        except (KeyError, ValueError, TypeError):
            continue
        scanned_at = _plausible_scan_time(item.get("scanned_at"), event, now)
        result = _check(request, event, _token(item), ceremony, scanned_at)
        synced += 1
        if result["result"] != "already":
            continue
        link = _arrival(event, _token(item), ceremony)
        if link is None:  # invité supprimé entre-temps
            continue
        resend = link["scanned_by_id"] == request.user.id and abs(link["arrived_at"] - scanned_at) < timedelta(seconds=1)
        if not resend:
            # Laissé entrer hors ligne ici alors qu'il était déjà entré
            # ailleurs : le même carton a servi deux fois.
            conflicts.append({
                "name": result["name"],
                "ceremony": ceremony.name,
                "first_scan": result["first_scan"],
                "scanned_at": scanned_at.isoformat(),
            })
            logger.warning(
                "Carton utilisé deux fois hors ligne : événement %s, cérémonie %s, invité %s",
                event.pk, ceremony.pk, link["guest_id"],
            )
    return JsonResponse({"synced": synced, "conflicts": conflicts})


def _arrival(event, token, ceremony):
    """Premier passage enregistré. Sert à distinguer un second passage d'un
    même scan renvoyé (réponse de synchronisation perdue en route) : même
    contrôleur, même heure."""
    if not token:
        return None
    return (
        GuestCeremony.objects.filter(guest__event=event, guest__qr_token=token, ceremony=ceremony)
        .values("arrived_at", "scanned_by_id", "guest_id")
        .first()
    )
