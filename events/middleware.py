"""Redirection des anciennes adresses d'événement vers l'actuelle."""

import re

from django.http import HttpResponseRedirect
from django.urls import get_script_prefix

from .models import EventSlugAlias

# /<adresse>/… (pages publiques) et /tableau/<adresse>/… (organisateur).
OLD_ADDRESS = re.compile(r"^/(?P<prefix>tableau/)?(?P<slug>[-a-zA-Z0-9_]+)(?P<rest>/.*)$")


class OldEventAddressMiddleware:
    """Sur une page introuvable (GET ou HEAD), si l'adresse est une ancienne
    adresse d'événement, redirige vers la même page sous l'adresse actuelle.
    Ne coûte une requête que pour les 404."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code != 404 or request.method not in ("GET", "HEAD"):
            return response
        match = OLD_ADDRESS.match(request.path_info)
        if not match:
            return response
        alias = EventSlugAlias.objects.select_related("event").filter(slug=match["slug"]).first()
        if alias is None:
            return response
        url = f"{get_script_prefix()}{match['prefix'] or ''}{alias.event.slug}{match['rest']}"
        if request.META.get("QUERY_STRING"):
            url += "?" + request.META["QUERY_STRING"]
        # Temporaire (302) : l'organisateur peut revenir à l'ancienne adresse.
        return HttpResponseRedirect(url)
