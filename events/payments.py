"""Paiement des formules via un agrégateur ivoirien (Mobile Money et carte).

Le backend "fake" valide le paiement tout de suite : uniquement pour le
développement. Pour la production, écrire un backend CinetPay, PayDunya ou
Hub2 qui :
  1. crée la transaction chez l'agrégateur et renvoie l'URL de paiement ;
  2. vérifie, dans verify(request), la notification reçue sur
     payment_webhook : signature (en-têtes et corps bruts de la requête) et
     confirmation auprès de l'API de l'agrégateur (ne jamais croire le
     contenu du webhook seul). verify renvoie un WebhookResult avec le
     montant réellement payé : payment_webhook refuse un montant différent
     du montant attendu, puis appelle payment.mark_paid() ;
  3. annule chez l'agrégateur, dans cancel(), une transaction remplacée par
     un nouveau paiement (le lien de paiement de l'ancienne ne doit plus
     marcher). Si l'agrégateur ne sait pas annuler, ne rien faire : un
     paiement confirmé malgré tout est enregistré et la somme payée en trop
     est marquée « à rembourser » (admin, filtre « À rembourser »).
"""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Payment

logger = logging.getLogger("mesmogos")


@dataclass(frozen=True)
class WebhookResult:
    """Notification vérifiée auprès de l'agrégateur."""

    reference: str  # Payment.reference
    status: str  # Payment.Status.PAID ou Payment.Status.FAILED
    provider_reference: str = ""
    amount: int | None = None  # FCFA réellement payés ; None si l'agrégateur ne le donne pas


class FakeBackend:
    def start(self, request, payment):
        if not settings.DEBUG:
            raise ImproperlyConfigured("PAYMENT_BACKEND=fake est interdit en production.")
        payment.method = "test"
        payment.save(update_fields=["method"])
        payment.mark_paid(provider_reference=f"FAKE-{payment.reference[:8]}")
        return reverse("events:payment_return", args=[payment.reference])

    def verify(self, request: HttpRequest) -> WebhookResult | None:
        """Le paiement de test est validé dans start() : rien à recevoir."""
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
def payment_webhook(request: HttpRequest) -> HttpResponse:
    # Le backend lit lui-même la requête (corps brut, en-têtes de signature,
    # JSON ou formulaire selon l'agrégateur) et la vérifie.
    result = get_backend().verify(request)
    if result is None:
        return HttpResponse(status=204)
    payment = Payment.objects.filter(reference=result.reference).first()
    if payment is None:
        logger.warning("Webhook paiement : référence inconnue %s", result.reference)
        return HttpResponse(status=204)
    if result.status == Payment.Status.PAID:
        if result.amount is not None and result.amount != payment.amount:
            # Montant modifié en route ou paiement partiel : rien n'est activé,
            # à régler à la main (action « Valider le paiement » de l'admin).
            logger.error(
                "Webhook paiement %s : %s FCFA reçus pour %s attendus, formule non activée",
                payment.reference, result.amount, payment.amount,
            )
            return HttpResponse("ok")
        payment.mark_paid(result.provider_reference)
    elif result.status == Payment.Status.FAILED and payment.status == Payment.Status.PENDING:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status"])
    return HttpResponse("ok")
