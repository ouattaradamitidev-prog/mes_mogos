"""Confirmation de l'adresse e-mail par code.

Une adresse saisie n'est enregistrée comme confirmée qu'après la saisie du
code qui y a été envoyé : une faute de frappe ne peut donc pas servir à
récupérer le compte (accounts/recovery.py n'accepte que les adresses
confirmées).

L'adresse en cours de confirmation est gardée dans la session. Elle ne
remplace celle du compte qu'une fois le code saisi.
"""

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import devices, limits
from .forms import CodeForm
from .models import PhoneCode

PENDING_KEY = "email_pending"
Purpose = PhoneCode.Purpose


class EmailForm(forms.Form):
    email = forms.EmailField(label="Adresse e-mail", widget=forms.EmailInput(attrs={"autocomplete": "email"}))


def send_email_code(request, user, email):
    """Envoie un code à `email` et la retient comme adresse à confirmer.
    Renvoie limits.OK ou la raison du refus. En cas de refus, l'adresse en
    attente ne change pas, pour qu'un ancien code ne puisse jamais confirmer
    une autre adresse."""
    email = email.strip().lower()
    status = limits.check_send(request, user.phone, Purpose.EMAIL_VERIFY)
    if status != limits.OK:
        return status
    code = PhoneCode.issue(user.phone, Purpose.EMAIL_VERIFY, ip=limits.client_ip(request))
    request.session[PENDING_KEY] = email
    send_mail(
        f"{settings.PLATFORM_NAME} : confirmez votre adresse e-mail",
        f"Bonjour {user.name},\n\n"
        f"Votre code de confirmation est {code}. Il expire dans 10 minutes.\n\n"
        "Cette adresse vous permettra de récupérer votre compte si vous perdez l'accès à votre "
        "numéro de téléphone. Si vous n'avez rien demandé, ignorez ce message.\n\n"
        f"L'équipe {settings.PLATFORM_NAME}",
        None,
        [email],
    )
    return limits.OK


@login_required
def email_settings(request):
    """Saisir ou corriger son adresse, puis recevoir un code pour la confirmer."""
    user = request.user
    pending = request.session.get(PENDING_KEY)
    form = EmailForm(request.POST or None, initial={"email": pending or user.email})
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        if email == (user.email or "").lower() and user.email_verified:
            messages.info(request, "Cette adresse est déjà confirmée.")
            return redirect("accounts:email")
        status = send_email_code(request, user, email)
        if status == limits.OK:
            messages.success(request, f"Un code a été envoyé à {email}.")
        else:
            messages.info(request, limits.MESSAGES[status])
        return redirect("accounts:email")
    return render(
        request,
        "accounts/email.html",
        {"form": form, "code_form": CodeForm() if request.session.get(PENDING_KEY) else None, "pending": request.session.get(PENDING_KEY)},
    )


@login_required
@require_POST
def email_verify(request):
    user, pending = request.user, request.session.get(PENDING_KEY)
    if not pending:
        return redirect("accounts:email")
    code_form = CodeForm(request.POST)
    if code_form.is_valid() and PhoneCode.verify(user.phone, code_form.cleaned_data["code"], Purpose.EMAIL_VERIFY):
        user.email = pending
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email", "email_verified_at"])
        request.session.pop(PENDING_KEY, None)
        messages.success(request, "Adresse e-mail confirmée. Elle vous permettra de récupérer votre compte si besoin.")
        # Cet appareil a servi à confirmer l'adresse : il devient de confiance.
        return devices.trust(request, redirect(settings.LOGIN_REDIRECT_URL), user)
    if code_form.is_valid():
        code_form.add_error("code", limits.wrong_code_message(user.phone))
    return render(
        request,
        "accounts/email.html",
        {"form": EmailForm(initial={"email": pending}), "code_form": code_form, "pending": pending},
    )


@login_required
@require_POST
def email_resend(request):
    pending = request.session.get(PENDING_KEY)
    if not pending:
        return redirect("accounts:email")
    status = send_email_code(request, request.user, pending)
    if status == limits.OK:
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, limits.MESSAGES[status])
    return redirect("accounts:email")
