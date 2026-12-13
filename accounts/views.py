from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import devices, limits
from .forms import CodeForm, CurrentPhoneForm, PhoneChangeForm, PhoneForm
from .models import PhoneCode, User
from .sms import send_sms


def _safe_next(request, default):
    nxt = request.POST.get("next") or request.GET.get("next") or request.session.get("login_next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


def issue_code(request, phone, label="votre code", purpose=PhoneCode.Purpose.LOGIN):
    """Envoie un code par SMS si les limites le permettent (accounts/limits.py).
    Renvoie limits.OK ou la raison du refus (TOO_SOON, LIMITED, LOCKED)."""
    status = limits.check_send(request, phone, purpose)
    if status != limits.OK:
        return status
    code = PhoneCode.issue(phone, purpose, ip=limits.client_ip(request))
    send_sms(phone, f"{settings.PLATFORM_NAME} : {label} est {code}. Il expire dans 10 minutes.")
    return limits.OK


def send_login_code(request, phone):
    """Envoie un code de connexion. Renvoie le statut de limits. Si un code
    est déjà en route (TOO_SOON), la page de saisie reste accessible."""
    status = issue_code(request, phone)
    if status in (limits.OK, limits.TOO_SOON):
        request.session["login_phone"] = phone
    return status


def announce(request, status):
    """Message pour un renvoi de code."""
    if status == limits.OK:
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, limits.MESSAGES[status])


def login_phone(request):
    if request.user.is_authenticated:
        return redirect(_safe_next(request, reverse(settings.LOGIN_REDIRECT_URL)))
    form = PhoneForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        phone = form.cleaned_data["phone"]
        status = send_login_code(request, phone)
        if status in (limits.OK, limits.TOO_SOON):
            request.session["login_next"] = _safe_next(request, "")
            if status == limits.TOO_SOON:
                messages.info(request, limits.MESSAGES[status])
            return redirect("accounts:verify")
        form.add_error("phone", limits.MESSAGES[status])
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


def verify_code(request):
    phone = request.session.get("login_phone")
    if not phone:
        return redirect("accounts:login")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if PhoneCode.verify(phone, form.cleaned_data["code"]):
            user, _ = User.objects.get_or_create_by_phone(phone, request.session.get("pending_name", ""))
            nxt = _safe_next(request, reverse(settings.LOGIN_REDIRECT_URL))
            for key in ("login_phone", "login_next", "pending_name"):
                request.session.pop(key, None)
            if devices.needs_check(request, user):
                # Appareil inconnu et e-mail confirmé : second code par e-mail
                # (protège contre une puce réattribuée).
                return devices.start_check(request, user, nxt)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect(nxt)
        form.add_error("code", limits.wrong_code_message(phone))
    return render(request, "accounts/verify.html", {"form": form, "phone": phone})


@require_POST
def resend_code(request):
    phone = request.session.get("login_phone")
    if not phone:
        return redirect("accounts:login")
    announce(request, send_login_code(request, phone))
    return redirect("accounts:verify")


@require_POST
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)


@login_required
@require_POST
def logout_everywhere(request):
    """Déconnecte tous les autres appareils (téléphone perdu ou prêté) et
    oublie les appareils de confiance. Cet appareil reste connecté."""
    request.user.end_other_sessions(request)
    messages.success(request, "Vos autres appareils ont été déconnectés.")
    response = redirect(settings.LOGIN_REDIRECT_URL)
    return devices.trust(request, response, request.user) if request.user.email_verified else response


# --- Changement de numéro --------------------------------------------------

PHONE_CHANGE_KEY = "phone_change"
# Contrôle de l'ancien numéro : valable 10 minutes, 5 erreurs au plus.
CURRENT_OK_KEY = "phone_change_current_ok"
CURRENT_FAILS_KEY = "phone_change_current_fails"
CURRENT_OK_SECONDS = 600
CURRENT_MAX_FAILS = 5


def _current_phone_checked(request):
    checked_at = request.session.get(CURRENT_OK_KEY)
    return bool(checked_at) and timezone.now().timestamp() - checked_at < CURRENT_OK_SECONDS


@login_required
def phone_change(request):
    """Étape 1 : l'utilisateur retape son numéro actuel (aucun code n'est
    envoyé dessus : la puce peut être perdue). Étape 2 : il saisit son
    nouveau numéro, qui reçoit un code de confirmation."""
    if not _current_phone_checked(request):
        return _check_current_phone(request)
    form = PhoneChangeForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        phone = form.cleaned_data["phone"]
        status = issue_code(request, phone, "votre code de changement de numéro", PhoneCode.Purpose.PHONE_CHANGE)
        if status in (limits.OK, limits.TOO_SOON):
            request.session[PHONE_CHANGE_KEY] = phone
            if status == limits.TOO_SOON:
                messages.info(request, limits.MESSAGES[status])
            return redirect("accounts:phone_change_verify")
        form.add_error("phone", limits.MESSAGES[status])
    return render(request, "accounts/phone_change.html", {"form": form})


def _check_current_phone(request):
    fails = request.session.get(CURRENT_FAILS_KEY, 0)
    if fails >= CURRENT_MAX_FAILS:
        # Trop d'erreurs : on ferme la session, il faudra se reconnecter
        # par code SMS avant de réessayer.
        logout(request)
        messages.error(request, "Trop d'essais. Reconnectez-vous pour changer de numéro.")
        return redirect("accounts:login")
    form = CurrentPhoneForm(request.POST or None, user=request.user)
    if request.method == "POST":
        if form.is_valid():
            request.session[CURRENT_OK_KEY] = timezone.now().timestamp()
            request.session.pop(CURRENT_FAILS_KEY, None)
            return redirect("accounts:phone_change")
        request.session[CURRENT_FAILS_KEY] = fails + 1
    return render(request, "accounts/phone_change_current.html", {"form": form})


@login_required
def phone_change_verify(request):
    """Étape 2 : le code reçu sur le nouveau numéro prouve qu'il appartient
    bien à l'utilisateur. Le compte, ses événements et ses inscriptions
    passent alors sur ce numéro."""
    new_phone = request.session.get(PHONE_CHANGE_KEY)
    if not new_phone or not _current_phone_checked(request):
        return redirect("accounts:phone_change")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if PhoneCode.verify(new_phone, form.cleaned_data["code"], PhoneCode.Purpose.PHONE_CHANGE):
            old_phone = request.user.phone
            if apply_phone_change(request.user, new_phone):
                for key in (PHONE_CHANGE_KEY, CURRENT_OK_KEY):
                    request.session.pop(key, None)
                # Les autres appareils connectés sont déconnectés ; celui-ci reste.
                request.user.end_other_sessions(request)
                response = redirect(settings.LOGIN_REDIRECT_URL)
                send_sms(
                    old_phone,
                    f"{settings.PLATFORM_NAME} : le numéro de votre compte a été remplacé. "
                    "Si vous n'êtes pas à l'origine de ce changement, contactez le support.",
                )
                messages.success(request, "Votre numéro a été changé. Utilisez désormais le nouveau pour vous connecter.")
                return devices.trust(request, response, request.user) if request.user.email_verified else response
            request.session.pop(PHONE_CHANGE_KEY, None)
            messages.error(request, "Ce numéro vient d'être utilisé par un autre compte.")
            return redirect("accounts:phone_change")
        form.add_error("code", limits.wrong_code_message(new_phone))
    return render(request, "accounts/phone_change_verify.html", {"form": form, "phone": new_phone})


@login_required
@require_POST
def phone_change_resend(request):
    new_phone = request.session.get(PHONE_CHANGE_KEY)
    if not new_phone:
        return redirect("accounts:phone_change")
    announce(request, issue_code(request, new_phone, "votre code de changement de numéro", PhoneCode.Purpose.PHONE_CHANGE))
    return redirect("accounts:phone_change_verify")


def apply_phone_change(user, new_phone):
    """Remplace le numéro du compte et celui de ses inscriptions. Renvoie
    False si le numéro a été pris entre-temps par un autre compte."""
    from events.models import Guest

    try:
        with transaction.atomic():
            if User.objects.filter(phone=new_phone).exclude(pk=user.pk).exists():
                return False
            user.phone = new_phone
            user.save(update_fields=["phone"])
            # Les rappels et SMS d'un événement partent vers Guest.phone :
            # on le met à jour partout, sauf si l'organisateur de cet
            # événement a déjà ajouté le nouveau numéro sur sa liste (il
            # restera alors deux lignes, à fusionner à la main).
            for guest in Guest.objects.filter(user=user).exclude(phone=new_phone):
                if not Guest.objects.filter(event_id=guest.event_id, phone=new_phone).exists():
                    guest.phone = new_phone
                    guest.save(update_fields=["phone"])
    except IntegrityError:
        return False
    return True
