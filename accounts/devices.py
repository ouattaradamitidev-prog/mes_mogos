"""Appareils de confiance : protection contre les puces réattribuées.

Un numéro de téléphone peut être réattribué par l'opérateur à quelqu'un
d'autre. Le nouveau titulaire recevrait alors les codes SMS du compte. Pour
les comptes qui ont une adresse e-mail confirmée, une connexion depuis un
appareil inconnu demande donc, après le code SMS, un second code envoyé par
e-mail.

Un appareil devient « de confiance » quand ce second code a été saisi (ou
quand l'adresse e-mail y a été confirmée, ou le compte récupéré). Il reçoit
un cookie signé valable un an. Le cookie contient l'identifiant du compte et
un jeton tiré de l'empreinte des sessions : quand toutes les sessions du
compte sont fermées (changement de numéro, récupération), les appareils de
confiance sont oubliés eux aussi.
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.core import signing
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import limits
from .forms import CodeForm
from .models import PhoneCode, User

COOKIE = "mm_appareil"
SALT = "mesmogos.trusted-device"
MAX_AGE = 365 * 24 * 3600
MAX_ACCOUNTS_PER_DEVICE = 5  # un téléphone partagé en famille
SESSION_KEY = "device_check"
CHECK_SECONDS = 600
Purpose = PhoneCode.Purpose


def _entry(user):
    return f"{user.pk}:{user.get_session_auth_hash()[:20]}"


def _entries(request):
    try:
        return signing.loads(request.COOKIES.get(COOKIE, ""), salt=SALT, max_age=MAX_AGE)
    except (signing.BadSignature, TypeError, ValueError):
        return []


def is_trusted(request, user):
    return _entry(user) in _entries(request)


def needs_check(request, user):
    return user.email_verified and not is_trusted(request, user)


def trust(request, response, user):
    """Ajoute cet appareil aux appareils de confiance du compte."""
    prefix = f"{user.pk}:"
    entries = [e for e in _entries(request) if isinstance(e, str) and not e.startswith(prefix)]
    entries = (entries + [_entry(user)])[-MAX_ACCOUNTS_PER_DEVICE:]
    response.set_cookie(
        COOKIE,
        signing.dumps(entries, salt=SALT),
        max_age=MAX_AGE,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )
    return response


def masked_email(email):
    name, _, domain = email.partition("@")
    return f"{name[:1]}•••@{domain}"


def _send(request, user):
    status = limits.check_send(request, user.phone, Purpose.DEVICE)
    if status != limits.OK:
        return status
    code = PhoneCode.issue(user.phone, Purpose.DEVICE, ip=limits.client_ip(request))
    send_mail(
        f"{settings.PLATFORM_NAME} : connexion depuis un nouvel appareil",
        f"Bonjour {user.name},\n\n"
        f"Quelqu'un se connecte à votre compte depuis un nouvel appareil. Code : {code}. "
        "Il expire dans 10 minutes.\n\n"
        "Si ce n'est pas vous, ne communiquez ce code à personne : sans lui, la connexion est "
        "impossible. Votre numéro a peut-être été réattribué ; contactez le support.\n\n"
        f"L'équipe {settings.PLATFORM_NAME}",
        None,
        [user.email],
    )
    return limits.OK


def start_check(request, user, next_url):
    """Le code SMS est bon mais l'appareil est inconnu : on retient la
    connexion en attente et on envoie le code par e-mail."""
    request.session[SESSION_KEY] = {"user": user.pk, "next": next_url, "at": timezone.now().timestamp()}
    status = _send(request, user)
    if status not in (limits.OK, limits.TOO_SOON):
        messages.info(request, limits.MESSAGES[status])
    return redirect("accounts:device")


def _pending_user(request):
    state = request.session.get(SESSION_KEY) or {}
    if not state.get("user") or timezone.now().timestamp() - state.get("at", 0) > CHECK_SECONDS:
        return None, state
    return User.objects.filter(pk=state["user"], is_active=True).first(), state


def device_check(request):
    user, state = _pending_user(request)
    if user is None:
        request.session.pop(SESSION_KEY, None)
        return redirect("accounts:login")
    form = CodeForm(request.POST or None)
    form.fields["code"].label = "Code reçu par e-mail"
    if request.method == "POST" and form.is_valid():
        if PhoneCode.verify(user.phone, form.cleaned_data["code"], Purpose.DEVICE):
            request.session.pop(SESSION_KEY, None)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return trust(request, redirect(state.get("next") or settings.LOGIN_REDIRECT_URL), user)
        form.add_error("code", limits.wrong_code_message(user.phone))
    return render(request, "accounts/device.html", {"form": form, "email": masked_email(user.email)})


@require_POST
def device_resend(request):
    user, _ = _pending_user(request)
    if user is None:
        return redirect("accounts:login")
    status = _send(request, user)
    if status == limits.OK:
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, limits.MESSAGES[status])
    return redirect("accounts:device")
