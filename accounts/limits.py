"""Limites d'envoi des codes et blocage après trop d'erreurs.

Chaque code envoyé (SMS ou e-mail) laisse une ligne PhoneCode avec le numéro
concerné, l'usage, la date et l'adresse IP du demandeur. Les limites se
comptent sur ces lignes, en base : elles valent donc pour tous les processus
du serveur, sans cache partagé.

Avant chaque envoi, check_send() vérifie dans l'ordre :
  1. le numéro n'est pas bloqué (trop de codes faux en 24 h) ;
  2. le dernier code de cet usage a plus d'une minute ;
  3. ce numéro a reçu moins de N codes dans l'heure et dans la journée ;
  4. cette adresse IP a demandé moins de N codes dans l'heure et la journée ;
  5. pour un SMS, le plafond quotidien de la plateforme n'est pas atteint.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import PhoneCode

logger = logging.getLogger("mesmogos")

OK = "ok"
TOO_SOON = "too_soon"
LIMITED = "limited"
LOCKED = "locked"

MESSAGES = {
    TOO_SOON: "Un code vient d'être envoyé. Patientez une minute avant d'en demander un autre.",
    LIMITED: "Trop de codes demandés. Réessayez plus tard.",
    LOCKED: "Trop de codes incorrects pour ce numéro. Réessayez demain ou contactez le support.",
}
WRONG_CODE = "Code incorrect ou expiré."

SMS_PURPOSES = [PhoneCode.Purpose.LOGIN, PhoneCode.Purpose.PHONE_CHANGE, PhoneCode.Purpose.GUEST]


def client_ip(request):
    """Adresse IP du visiteur. Derrière TRUSTED_PROXY_COUNT proxys de
    confiance, elle est lue dans X-Forwarded-For (jamais au-delà, sinon le
    visiteur pourrait l'inventer)."""
    count = settings.TRUSTED_PROXY_COUNT
    if count > 0:
        chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(chain) >= count:
            return chain[-count]
    return request.META.get("REMOTE_ADDR") or None


def check_send(request, phone, purpose):
    """Renvoie OK si un code peut être envoyé maintenant, sinon la raison."""
    if PhoneCode.locked(phone):
        return LOCKED
    if not PhoneCode.can_send(phone, purpose):
        return TOO_SOON
    now = timezone.now()
    hour, day = now - timedelta(hours=1), now - timedelta(days=1)
    codes = PhoneCode.objects
    by_number = codes.filter(phone=phone)
    if (
        by_number.filter(created_at__gte=hour).count() >= settings.OTP_MAX_PER_NUMBER_HOUR
        or by_number.filter(created_at__gte=day).count() >= settings.OTP_MAX_PER_NUMBER_DAY
    ):
        return LIMITED
    ip = client_ip(request)
    if ip:
        by_ip = codes.filter(ip=ip)
        if (
            by_ip.filter(created_at__gte=hour).count() >= settings.OTP_MAX_PER_IP_HOUR
            or by_ip.filter(created_at__gte=day).count() >= settings.OTP_MAX_PER_IP_DAY
        ):
            logger.warning("Limite d'envoi de codes atteinte pour l'IP %s", ip)
            return LIMITED
    if purpose in SMS_PURPOSES:
        if codes.filter(purpose__in=SMS_PURPOSES, created_at__gte=day).count() >= settings.SMS_CODES_DAILY_MAX:
            logger.critical("Plafond quotidien de SMS atteint (%s) : envois suspendus", settings.SMS_CODES_DAILY_MAX)
            return LIMITED
    return OK


def wrong_code_message(phone):
    return MESSAGES[LOCKED] if PhoneCode.locked(phone) else WRONG_CODE
