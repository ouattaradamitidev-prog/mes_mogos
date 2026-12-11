"""Contrôle à l'entrée.

La page de scan télécharge la liste des invités avant l'événement et la garde
sur le téléphone (localStorage) : le scan marche même sans réseau. Les arrivées
enregistrées hors ligne sont envoyées au serveur dès que le réseau revient
(scan_sync), qui fait foi en cas de conflit.
"""

import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from .models import Ceremony, Guest, GuestCeremony
from .permissions import SCAN, get_event_for_role
from .services import scan_result


@login_required
def scan_page(request, slug):
    event = get_event_for_role(request.user, slug, SCAN)
    if not event.plan.qr_codes:
        return render(request, "events/scan_unavailable.html", {"event": event})
    return render(request, "events/scan.html", {"event": event, "ceremonies": event.ceremonies.all()})


@login_required
def scan_data(request, slug):
    """Liste des invités pour le mode hors ligne. Ne contient que ce qu'il
    faut pour accueillir : nom, places, table, cérémonies, arrivées."""
    event = get_event_for_role(request.user, slug, SCAN)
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


def _check(request, event, payload, ceremony, scanned_at=None):
    token = Guest.token_from_payload(payload or "")
    guest = Guest.objects.filter(event=event, qr_token=token, status=Guest.Status.CONFIRMED).first() if token else None
    result = scan_result(guest, ceremony)
    link = result.pop("_link", None)
    if link is not None:
        link.arrived_at = scanned_at or timezone.now()
        link.scanned_by = request.user
        link.save(update_fields=["arrived_at", "scanned_by"])
    return result


@login_required
@require_POST
def scan_check(request, slug):
    event = get_event_for_role(request.user, slug, SCAN)
    try:
        body = json.loads(request.body)
        ceremony = get_object_or_404(Ceremony, pk=int(body["ceremony"]), event=event)
    except (ValueError, KeyError, TypeError):
        return HttpResponseBadRequest()
    return JsonResponse(_check(request, event, body.get("payload"), ceremony))


@login_required
@require_POST
def scan_sync(request, slug):
    """Reçoit les scans faits hors ligne : [{payload, ceremony, scanned_at}]."""
    event = get_event_for_role(request.user, slug, SCAN)
    try:
        items = json.loads(request.body)["scans"][:2000]
    except (ValueError, KeyError, TypeError):
        return HttpResponseBadRequest()
    ceremonies = {c.pk: c for c in event.ceremonies.all()}
    results = []
    for item in items:
        try:
            ceremony = ceremonies[int(item["ceremony"])]
        except (KeyError, ValueError, TypeError):
            continue
        scanned_at = parse_datetime(item.get("scanned_at") or "") or timezone.now()
        results.append(_check(request, event, item.get("payload"), ceremony, scanned_at))
    return JsonResponse({"synced": len(results)})
