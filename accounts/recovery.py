"""Récupération du compte par e-mail, pour qui n'a plus accès à son numéro
(puce perdue, volée ou changée) et n'est plus connecté.

1. L'utilisateur saisit son ancien numéro. Si un compte avec ce numéro a une
   adresse e-mail, un code y est envoyé. La réponse est la même qu'il y ait
   un compte ou non : on ne révèle pas qui est inscrit sur la plateforme.
2. Il saisit le code reçu par e-mail.
3. Il saisit son nouveau numéro, qui reçoit un code par SMS.
4. Ce code confirmé, le compte passe sur le nouveau numéro et il est connecté.

Les comptes de l'équipe (is_staff) sont exclus : ils passent par l'équipe
technique.
"""

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import devices, limits
from .forms import CodeForm, PhoneChangeForm, PhoneForm
from .models import PhoneCode, User
from .tasks import queue_sms
from .views import apply_phone_change, issue_code

logger = logging.getLogger("mesmogos")
SESSION_KEY = "account_recovery"
VERIFIED_SECONDS = 600  # temps laissé pour choisir le nouveau numéro
Purpose = PhoneCode.Purpose


def _recoverable_user(phone):
    # Seule une adresse confirmée par code peut servir : une adresse mal
    # saisie n'enverra jamais de code de récupération.
    return (
        User.objects.filter(phone=phone, is_active=True, is_staff=False, email_verified_at__isnull=False)
        .exclude(email="")
        .first()
    )


def _state(request):
    return request.session.get(SESSION_KEY) or {}


def _save(request, **values):
    state = _state(request)
    state.update(values)
    request.session[SESSION_KEY] = state


def _verified_user(request):
    """Le compte dont l'e-mail a été prouvé il y a moins de 10 minutes."""
    state = _state(request)
    if not state.get("user") or timezone.now().timestamp() - state.get("verified_at", 0) > VERIFIED_SECONDS:
        return None
    return User.objects.filter(pk=state["user"], is_active=True, is_staff=False).first()


def _send_email_code(request, phone):
    """Envoie le code par e-mail si le compte existe et a un e-mail confirmé.
    Sans compte, on fait le même travail de hachage pour que le temps de
    réponse ne trahisse rien. Les limites d'envoi s'appliquent en silence :
    un message différent révélerait qu'un compte existe."""
    user = _recoverable_user(phone)
    if user is None or limits.check_send(request, phone, Purpose.RECOVERY) != limits.OK:
        make_password("leurre")
        return
    code = PhoneCode.issue(phone, Purpose.RECOVERY, ip=limits.client_ip(request))
    try:
        _send_recovery_mail(user, code)
    except Exception:
        # Une erreur 500 ici, et seulement ici, révélerait que le compte
        # existe : on la journalise et la page répond comme d'habitude.
        logger.exception("E-mail de récupération non envoyé (compte %s)", user.pk)


def _send_recovery_mail(user, code):
    send_mail(
        f"{settings.PLATFORM_NAME} : récupération de votre compte",
        f"Bonjour {user.name},\n\n"
        f"Votre code de récupération est {code}. Il expire dans 10 minutes.\n\n"
        "Il sert à rattacher votre compte à un nouveau numéro de téléphone. Si vous n'avez rien "
        "demandé, ignorez ce message : votre compte reste inchangé.\n\n"
        f"L'équipe {settings.PLATFORM_NAME}",
        None,
        [user.email],
    )


def _page(request, step, form, **extra):
    return render(request, "accounts/recovery.html", {"step": step, "form": form, **extra})


def recovery_start(request):
    if request.user.is_authenticated:
        return redirect("accounts:phone_change")
    form = PhoneForm(request.POST or None)
    form.fields["phone"].label = "Votre ancien numéro"
    form.fields["phone"].help_text = "Celui avec lequel vous vous connectiez."
    if request.method == "POST" and form.is_valid():
        phone = form.cleaned_data["phone"]
        request.session[SESSION_KEY] = {"phone": phone, "email_sent_at": timezone.now().timestamp()}
        _send_email_code(request, phone)
        return redirect("accounts:recovery_code")
    return _page(request, "start", form)


def recovery_code(request):
    phone = _state(request).get("phone")
    if request.user.is_authenticated or not phone:
        return redirect("accounts:recovery")
    form = CodeForm(request.POST or None)
    form.fields["code"].label = "Code reçu par e-mail"
    if request.method == "POST" and form.is_valid():
        user = _recoverable_user(phone)
        if user and PhoneCode.verify(phone, form.cleaned_data["code"], Purpose.RECOVERY):
            _save(request, user=user.pk, verified_at=timezone.now().timestamp())
            return redirect("accounts:recovery_phone")
        form.add_error("code", "Code incorrect ou expiré.")
    return _page(request, "code", form, resend=True)


def recovery_phone(request):
    user = _verified_user(request)
    if request.user.is_authenticated or user is None:
        return redirect("accounts:recovery")
    form = PhoneChangeForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        new_phone = form.cleaned_data["phone"]
        status = issue_code(request, new_phone, "votre code de changement de numéro", Purpose.PHONE_CHANGE)
        if status in (limits.OK, limits.TOO_SOON):
            _save(request, new_phone=new_phone)
            if status == limits.TOO_SOON:
                messages.info(request, limits.MESSAGES[status])
            return redirect("accounts:recovery_confirm")
        form.add_error("phone", limits.MESSAGES[status])
    return _page(request, "phone", form)


def recovery_confirm(request):
    user = _verified_user(request)
    new_phone = _state(request).get("new_phone")
    if request.user.is_authenticated or user is None or not new_phone:
        return redirect("accounts:recovery")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if PhoneCode.verify(new_phone, form.cleaned_data["code"], Purpose.PHONE_CHANGE):
            old_phone = user.phone
            if not apply_phone_change(user, new_phone):
                _save(request, new_phone=None)
                messages.error(request, "Ce numéro vient d'être utilisé par un autre compte.")
                return redirect("accounts:recovery_phone")
            request.session.pop(SESSION_KEY, None)
            # Un voleur resté connecté sur l'ancien téléphone est déconnecté.
            user.end_other_sessions()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            _notify_change(user, old_phone)
            messages.success(request, "Compte récupéré. Utilisez désormais votre nouveau numéro pour vous connecter.")
            return devices.trust(request, redirect(settings.LOGIN_REDIRECT_URL), user)
        form.add_error("code", limits.wrong_code_message(new_phone))
    return _page(request, "confirm", form, resend=True, phone=new_phone)


@require_POST
def recovery_resend(request):
    state = _state(request)
    if request.user.is_authenticated or not state.get("phone"):
        return redirect("accounts:recovery")
    if state.get("new_phone") and _verified_user(request):
        status = issue_code(request, state["new_phone"], "votre code de changement de numéro", Purpose.PHONE_CHANGE)
        target = "accounts:recovery_confirm"
    else:
        # Délai suivi dans la session, pas en base : le message ne doit pas
        # dépendre de l'existence d'un compte pour ce numéro.
        now = timezone.now().timestamp()
        status = limits.OK if now - state.get("email_sent_at", 0) >= settings.OTP_RESEND_SECONDS else limits.TOO_SOON
        if status == limits.OK:
            _save(request, email_sent_at=now)
            _send_email_code(request, state["phone"])
        target = "accounts:recovery_code"
    if status == limits.OK:
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, limits.MESSAGES[status])
    return redirect(target)


def _notify_change(user, old_phone):
    message = (
        f"{settings.PLATFORM_NAME} : le numéro de votre compte a été remplacé après une récupération par e-mail. "
        "Si vous n'êtes pas à l'origine de ce changement, contactez le support."
    )
    # Le changement est déjà fait : une panne d'envoi ne doit pas afficher
    # une erreur à l'utilisateur, qui croirait sa récupération échouée.
    try:
        queue_sms(old_phone, message)
    except Exception:
        logger.exception("SMS de prévenance non envoyé (compte %s)", user.pk)
    send_mail(f"{settings.PLATFORM_NAME} : numéro de téléphone modifié", message, None, [user.email], fail_silently=True)
