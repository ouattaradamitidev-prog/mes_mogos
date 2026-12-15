"""Envoi des SMS en arrière-plan (voir TASKS dans config/settings.py).

Le fournisseur peut mettre plusieurs secondes à répondre : la page qui
demande un code répond tout de suite, le worker envoie le SMS.
"""

import logging

from django.tasks import task

from .sms import send_sms

logger = logging.getLogger("mesmogos")


@task(priority=50)
def send_sms_task(phone, message):
    """Priorité haute : un code de connexion ou d'invité est attendu par
    quelqu'un devant son écran."""
    if not send_sms(phone, message):
        logger.warning("SMS non envoyé à %s", phone[-4:].rjust(len(phone), "*"))
        return False
    return True


def queue_sms(phone, message):
    send_sms_task.enqueue(phone, message)
