"""Limites d'envoi des codes et blocage après trop d'erreurs.

Chaque code envoyé (SMS ou e-mail) laisse une ligne PhoneCode avec le numéro
concerné, l'usage, la date et l'adresse IP du demandeur. Les limites se
comptent sur ces lignes, en base : elles valent donc pour tous les processus
du serveur, sans cache partagé.

Avant chaque envoi, check_send() vérifie dans l'ordre :
  1. le numéro n'est pas bloqué (trop de codes faux en 24 h) ;
  2. le dernier code de cet usage a plus d'une minute ;
  3. ce numéro a reçu moins de N codes dans l'heure et dans la journée ;
  4. cette adresse IP a demandé moins de N codes dans l'heure et la journée
     (sauf codes des invités, voir plus bas) ;
  5. pour un SMS, le plafond quotidien n'est pas atteint : un pour les
     connexions, un autre pour les codes des invités.

Codes des invités (lien commun) : ils ne partent que vers des numéros de la
liste d'un organisateur, déjà limités chacun par l'étape 3. Ils ne sont pas
comptés par adresse IP : des centaines d'invités ouvrent le lien dans la
même heure, souvent derrière la même adresse (réseau mobile, wifi de la
salle). Ils ont leur propre plafond quotidien : un grand mariage ne peut pas
empêcher les organisateurs de se connecter.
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

ACCOUNT_SMS_PURPOSES = [PhoneCode.Purpose.LOGIN, PhoneCode.Purpose.PHONE_CHANGE]
GUEST_PURPOSES = [PhoneCode.Purpose.GUEST]
SMS_PURPOSES = ACCOUNT_SMS_PURPOSES + GUEST_PURPOSES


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


def event_daily_cap(event):
    """Codes d'invités que cet événement peut faire envoyer en 24 heures."""
    listed = event.guests.exclude(phone="").count()
    return max(settings.GUEST_SMS_CODES_PER_EVENT_MIN, listed * settings.GUEST_SMS_CODES_PER_GUEST)


def check_send(request, phone, purpose, event=None):
    """Renvoie OK si un code peut être envoyé maintenant, sinon la raison."""
    if PhoneCode.locked(phone, purpose):
        return LOCKED
    if not PhoneCode.can_send(phone, purpose):
        return TOO_SOON
    now = timezone.now()
    hour, day = now - timedelta(hours=1), now - timedelta(days=1)
    codes = PhoneCode.objects
    # Codes des invités comptés à part (voir PhoneCode._same_lock) : en
    # demander pour le numéro d'un invité n'empêche pas un organisateur qui
    # a ce numéro de recevoir son code de connexion.
    by_number = codes.filter(PhoneCode._same_lock(purpose), phone=phone)
    if (
        by_number.filter(created_at__gte=hour).count() >= settings.OTP_MAX_PER_NUMBER_HOUR
        or by_number.filter(created_at__gte=day).count() >= settings.OTP_MAX_PER_NUMBER_DAY
    ):
        return LIMITED
    ip = client_ip(request)
    if ip and purpose not in GUEST_PURPOSES:
        by_ip = codes.filter(ip=ip)
        if (
            by_ip.filter(created_at__gte=hour).count() >= settings.OTP_MAX_PER_IP_HOUR
            or by_ip.filter(created_at__gte=day).count() >= settings.OTP_MAX_PER_IP_DAY
        ):
            logger.warning("Limite d'envoi de codes atteinte pour l'IP %s", ip)
            return LIMITED
    if event is not None and codes.filter(event=event, created_at__gte=day).count() >= event_daily_cap(event):
        logger.warning("Plafond quotidien de SMS atteint pour l'événement %s", event.pk)
        return LIMITED
    for group, cap, label in (
        (ACCOUNT_SMS_PURPOSES, settings.SMS_CODES_DAILY_MAX, "connexions"),
        (GUEST_PURPOSES, settings.GUEST_SMS_CODES_DAILY_MAX, "invités"),
    ):
        if purpose in group and codes.filter(purpose__in=group, created_at__gte=day).count() >= cap:
            logger.critical("Plafond quotidien de SMS (%s) atteint (%s) : envois suspendus", label, cap)
            return LIMITED
    return OK


def wrong_code_message(phone, purpose=PhoneCode.Purpose.LOGIN):
    return MESSAGES[LOCKED] if PhoneCode.locked(phone, purpose) else WRONG_CODE
