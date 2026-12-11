"""Envoi des SMS et messages WhatsApp.

Le backend "console" écrit le message dans le terminal : pratique en local.
Pour la production, ajouter une classe qui appelle l'API du fournisseur choisi
et la déclarer dans BACKENDS.
"""

import logging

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


def send_sms(phone, message):
    return get_backend().send(phone, message)
