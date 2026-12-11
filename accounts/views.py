from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import CodeForm, PhoneForm
from .models import PhoneCode, User
from .sms import send_sms


def _safe_next(request, default):
    nxt = request.POST.get("next") or request.GET.get("next") or request.session.get("login_next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


def send_login_code(request, phone):
    """Envoie un code, sauf si le dernier a moins de OTP_RESEND_SECONDS.
    Renvoie False si l'envoi est refusé pour cause de délai."""
    last = PhoneCode.last_sent_at(phone)
    if last and last > timezone.now() - timedelta(seconds=settings.OTP_RESEND_SECONDS):
        return False
    code = PhoneCode.issue(phone)
    send_sms(phone, f"{settings.PLATFORM_NAME} : votre code est {code}. Il expire dans 10 minutes.")
    request.session["login_phone"] = phone
    return True


def login_phone(request):
    if request.user.is_authenticated:
        return redirect(_safe_next(request, reverse(settings.LOGIN_REDIRECT_URL)))
    form = PhoneForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        phone = form.cleaned_data["phone"]
        request.session["login_next"] = _safe_next(request, "")
        if not send_login_code(request, phone):
            request.session["login_phone"] = phone
            messages.info(request, "Un code vient déjà d'être envoyé. Patientez une minute avant d'en demander un autre.")
        return redirect("accounts:verify")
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
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect(nxt)
        form.add_error("code", "Code incorrect ou expiré.")
    return render(request, "accounts/verify.html", {"form": form, "phone": phone})


@require_POST
def resend_code(request):
    phone = request.session.get("login_phone")
    if not phone:
        return redirect("accounts:login")
    if send_login_code(request, phone):
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, "Patientez une minute avant de demander un nouveau code.")
    return redirect("accounts:verify")


@require_POST
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)
