import re

from django.test import override_settings

from accounts.models import User
from accounts.sms import MemoryBackend
from events.models import Plan
from events.services import create_event


def make_user(phone, name=""):
    return User.objects.create_user(phone, name)


def make_event(owner, plan="essentiel", **kw):
    data = {"event_type": "mariage", "title": "Mariage d'Awa et Yao"}
    data.update(kw)
    event = create_event(owner, data, plan=Plan.objects.get(code=plan))
    event.status = "publie"
    event.save()
    return event


def last_code(phone):
    for p, msg in reversed(MemoryBackend.outbox):
        if p == phone:
            m = re.search(r"\b(\d{6})\b", msg)
            if m:
                return m.group(1)
    return None


sms_memory = override_settings(SMS_BACKEND="memory", OTP_RESEND_SECONDS=0)


def open_link(client, guest):
    """Ouvre le lien personnel de l'invité sur ce « téléphone » (client de
    test) : il y est lié."""
    from django.urls import reverse

    return client.post(reverse("events:invitation", args=[guest.link_token]))
