"""Envoi des SMS et messages WhatsApp.

Le backend "console" écrit le message dans le terminal : pratique en local.
Pour la production, ajouter une classe qui appelle l'API du fournisseur choisi
et la déclarer dans BACKENDS.
"""

import logging
import unicodedata

from django.conf import settings

logger = logging.getLogger("mesmogos")


class ConsoleBackend:
    def send(self, phone, message):
        logger.info("SMS -> %s : %s", phone, message)
        return True


class MemoryBackend:
    """Pour les tests : garde les messages en mémoire."""

    outbox = []

    def send(self, phone, message):
        self.outbox.append((phone, message))
        return True


BACKENDS = {
    "console": ConsoleBackend,
    "memory": MemoryBackend,
}


def get_backend():
    return BACKENDS[settings.SMS_BACKEND]()


# Alphabet standard des SMS (GSM 03.38). Un seul caractère hors de cet
# alphabet fait passer tout le message en Unicode : 70 caractères par SMS au
# lieu de 160, donc souvent 2 SMS facturés au lieu d'1.
GSM_CHARS = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM_EXTENDED = set("^{}\\[~]|€")  # comptent double, mais restent dans l'alphabet
REPLACEMENTS = {
    "—": "-", "–": "-", "‑": "-", "’": "'", "‘": "'", "“": '"', "”": '"',
    "«": '"', "»": '"', "…": "...", "\u00a0": " ", "\u202f": " ", "œ": "oe", "Œ": "OE",
}


def to_gsm(text):
    """Remplace chaque caractère hors de l'alphabet standard par son plus
    proche équivalent (ê→e, ô→o, ç→c, — →-) ; é, è, à, ù restent tels quels.
    S'il reste un caractère sans équivalent (emoji, autre écriture), le texte
    est renvoyé tel quel : plus cher, mais lisible."""
    out = []
    for char in text:
        if char in GSM_CHARS or char in GSM_EXTENDED:
            out.append(char)
        elif char in REPLACEMENTS:
            out.append(REPLACEMENTS[char])
        else:
            base = unicodedata.normalize("NFKD", char)
            base = "".join(c for c in base if not unicodedata.combining(c))
            if not base or not all(c in GSM_CHARS for c in base):
                return text
            out.append(base)
    return "".join(out)


def send_sms(phone, message):
    return get_backend().send(phone, to_gsm(message))
