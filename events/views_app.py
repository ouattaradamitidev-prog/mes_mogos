"""Application installable (PWA) : service worker du site et page hors ligne.

Le service worker du site (portée « / ») :
- garde sur le téléphone les fichiers du site (CSS, scripts, polices, icônes)
  et la page « Vous êtes hors ligne » ;
- garde le carton de l'invité (page « mon carton » et son image) à chaque
  ouverture avec du réseau, pour qu'il s'affiche sans réseau le jour J ;
- ne garde rien d'autre : tableau de bord, invités, galerie, paiements
  passent toujours par le réseau.
La page de scan a son propre service worker (portée plus précise, voir
views_scan.py), qui prend le pas sur celui-ci pour cette page.
"""

import hashlib
import json

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse

APP_ASSETS = [
    "css/app.css",
    "js/app.js",
    "js/offline.js",
    "vendor/htmx-2.0.4.min.js",
    "landing/fonts/archivo.woff2",
    "landing/fonts/playfair.woff2",
    "landing/fonts/yellowtail.woff2",  # le logo, même hors ligne
    "site.webmanifest",
    "pwa/icon-192.png",
    "pwa/favicon-32.png",
]


def assets_version(paths, extra=b""):
    """Empreinte du contenu des fichiers : quand l'un change, le service
    worker change aussi et le téléphone télécharge la nouvelle version."""
    digest = hashlib.sha256(extra)
    for path in paths:
        found = finders.find(path)
        if not found and staticfiles_storage.exists(path):
            found = staticfiles_storage.path(path)
        if found:
            with open(found, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:12]


def service_worker(request):
    response = render(
        request,
        "app_sw.js",
        {
            # Valeurs déjà encodées en JSON (chaînes et liste JavaScript valides).
            "cache_name": json.dumps(f"mesmogos-app-{assets_version(APP_ASSETS)}"),
            "offline_url": json.dumps(reverse("offline")),
            "assets": json.dumps([static(path) for path in APP_ASSETS]),
        },
        content_type="application/javascript; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache"
    return response


def offline(request):
    """Page montrée quand une page est demandée sans réseau. Gardée sur le
    téléphone à l'installation : elle ne contient rien de personnel."""
    return render(request, "offline.html")
