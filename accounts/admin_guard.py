"""Limite des tentatives de connexion à l'administration.

L'administration est la seule partie du site qui se connecte par mot de
passe : sans limite, on pourrait essayer des mots de passe sans fin. Après
ADMIN_LOGIN_MAX_PER_IP échecs depuis une adresse IP, ou
ADMIN_LOGIN_MAX_PER_ACCOUNT sur un même compte, dans la fenêtre
ADMIN_LOGIN_WINDOW_MINUTES, les tentatives sont refusées sans même vérifier
le mot de passe.
"""

import functools
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.signals import user_login_failed
from django.dispatch import receiver
from django.http import HttpResponse
from django.utils import timezone

from .limits import client_ip
from .models import LoginFailure

logger = logging.getLogger("mesmogos")


def _since():
    return timezone.now() - timedelta(minutes=settings.ADMIN_LOGIN_WINDOW_MINUTES)


def _username(credentials):
    return str((credentials or {}).get("username") or (credentials or {}).get("phone") or "")[:64]


@receiver(user_login_failed)
def record_failure(sender, credentials, request=None, **kwargs):
    if request is None:
        return
    LoginFailure.objects.create(ip=client_ip(request), username=_username(credentials))


def is_blocked(request):
    since = _since()
    ip = client_ip(request)
    if ip and LoginFailure.objects.filter(ip=ip, created_at__gte=since).count() >= settings.ADMIN_LOGIN_MAX_PER_IP:
        return True
    username = str(request.POST.get("username", ""))[:64]
    return bool(username) and (
        LoginFailure.objects.filter(username=username, created_at__gte=since).count()
        >= settings.ADMIN_LOGIN_MAX_PER_ACCOUNT
    )


def guard_admin_login(login_view):
    @functools.wraps(login_view)
    def wrapper(request, *args, **kwargs):
        if request.method == "POST" and is_blocked(request):
            logger.warning("Connexion à l'administration bloquée (trop d'échecs) depuis %s", client_ip(request))
            return HttpResponse(
                f"Trop de tentatives de connexion. Réessayez dans {settings.ADMIN_LOGIN_WINDOW_MINUTES} minutes.",
                status=429,
                content_type="text/plain; charset=utf-8",
            )
        return login_view(request, *args, **kwargs)

    return wrapper
