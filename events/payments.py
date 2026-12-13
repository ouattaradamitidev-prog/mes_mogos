"""Paiement des formules via un agrégateur ivoirien (Mobile Money et carte).

Le backend "fake" valide le paiement tout de suite : uniquement pour le
développement. Pour la production, écrire un backend CinetPay, PayDunya ou
Hub2 qui :
  1. crée la transaction chez l'agrégateur et renvoie l'URL de paiement ;
  2. reçoit la confirmation sur payment_webhook, la VÉRIFIE auprès de l'API
     de l'agrégateur (ne jamais croire le contenu du webhook seul), puis
     appelle payment.mark_paid() ;
  3. annule chez l'agrégateur, dans cancel(), une transaction remplacée par
     un nouveau paiement (le lien de paiement de l'ancienne ne doit plus
     marcher). Si l'agrégateur ne sait pas annuler, ne rien faire : un
     paiement confirmé malgré tout est enregistré et la somme payée en trop
     est marquée « à rembourser » (admin, filtre « À rembourser »).
"""

import json
import logging

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse, HttpResponseBadRequest
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Payment

logger = logging.getLogger("mesmogos")


class FakeBackend:
    def start(self, request, payment):
        if not settings.DEBUG:
            raise ImproperlyConfigured("PAYMENT_BACKEND=fake est interdit en production.")
        payment.method = "test"
        payment.save(update_fields=["method"])
        payment.mark_paid(provider_reference=f"FAKE-{payment.reference[:8]}")
        return reverse("events:payment_return", args=[payment.reference])

    def verify(self, payload):
        return None

    def cancel(self, payment):
        """Rien à annuler : le paiement de test est validé tout de suite."""


BACKENDS = {"fake": FakeBackend}


def get_backend():
    return BACKENDS[settings.PAYMENT_BACKEND]()


def start_payment(request, payment):
    """Renvoie l'URL vers laquelle rediriger l'organisateur."""
    return get_backend().start(request, payment)


def cancel_payment(payment):
    """Annule chez l'agrégateur un paiement remplacé. Une erreur ici ne doit
    pas bloquer le nouveau paiement : mark_paid gère un éventuel doublon."""
    try:
        get_backend().cancel(payment)
    except Exception:
        logger.exception("Annulation du paiement %s impossible chez l'agrégateur", payment.reference)


@csrf_exempt
@require_POST
def payment_webhook(request):
    try:
        payload = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return HttpResponseBadRequest()
    result = get_backend().verify(payload)  # (reference, status, provider_ref) ou None
    if not result:
        return HttpResponse(status=204)
    reference, status, provider_ref = result
    payment = Payment.objects.filter(reference=reference).first()
    if payment is None:
        logger.warning("Webhook paiement : référence inconnue %s", reference)
        return HttpResponse(status=204)
    if status == Payment.Status.PAID:
        payment.mark_paid(provider_ref)
    elif status == Payment.Status.FAILED and payment.status == Payment.Status.PENDING:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status"])
    return HttpResponse("ok")
