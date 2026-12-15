"""Page de santé /sante/ pour la surveillance (docker, alerte de disponibilité).

Placée avant les autres middlewares : elle répond quel que soit le nom
d'hôte demandé et sans redirection HTTPS, pour que docker ou un service
d'alerte puisse l'appeler directement. Elle ne montre rien de personnel :
« ok » si la base de données répond, sinon une erreur 503.
"""

import logging

from django.db import connection
from django.http import HttpResponse

logger = logging.getLogger("mesmogos")

PATH = "/sante/"


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path != PATH:
            return self.get_response(request)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            logger.exception("Page de santé : base de données injoignable")
            return HttpResponse("base de données injoignable", status=503, content_type="text/plain")
        return HttpResponse("ok", content_type="text/plain")
