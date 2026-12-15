"""Côté invité : tout passe par son lien personnel /i/<jeton>/, sans compte.

Le lien est lié au premier téléphone qui l'ouvre (voir guest_links). Un
organisateur de l'événement connecté peut ouvrir le lien d'un invité pour
vérifier ce qu'il verra : il ne le lie pas à son téléphone.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts import limits
from accounts.forms import CodeForm
from accounts.models import PhoneCode
from accounts.views import issue_code
from config.files import private_file_response

from . import guest_links
from .forms import FOREIGN_HINT, GuestJoinForm, GuestReplyForm
from .models import Event, Guest
from .permissions import MANAGE, roles_for
from .services import save_reply, sends_sms
from .views_organizer import card_response


class _Access:
    """Ce que le visiteur d'un lien peut faire."""

    def __init__(self, guest, preview=False):
        self.guest, self.event, self.preview = guest, guest.event, preview


def _organizer_preview(request, event):
    user = request.user
    return user.is_authenticated and (user.is_superuser or bool(roles_for(user, event) & MANAGE))


def _guest(token):
    guest = get_object_or_404(Guest.objects.select_related("event__plan", "event__card_template"), link_token=token)
    if guest.event.status == Event.Status.ARCHIVED:
        raise Http404
    return guest


def _access(request, token):
    """L'accès du visiteur à ce lien, ou None si le lien n'est pas lié à ce
    téléphone (pas encore ouvert, ou ouvert ailleurs)."""
    guest = _guest(token)
    if _organizer_preview(request, guest.event):
        return _Access(guest, preview=True)
    if guest.event.status != Event.Status.PUBLISHED:
        raise Http404
    if guest_links.is_bound_here(request, guest):
        return _Access(guest)
    return None


def _refused(request, guest):
    """Page d'accueil (lien jamais ouvert) ou refus (ouvert ailleurs)."""
    if guest.device_hash:
        return _other_phone(request, guest)
    return render(request, "events/guest/welcome.html", {"event": guest.event, "guest": guest})


def _other_phone(request, guest):
    """Lien déjà ouvert ailleurs. Dans les formules avec SMS, l'invité qui a
    un numéro peut récupérer son carton ici, avec un code."""
    event = guest.event
    recover = sends_sms(event) and bool(guest.phone)
    return render(request, "events/guest/other_phone.html", {"event": event, "recover": recover}, status=403)


@never_cache
def invitation(request, token):
    if request.method == "POST":
        guest = _guest(token)
        if guest.event.status != Event.Status.PUBLISHED or _organizer_preview(request, guest.event):
            return redirect("events:invitation", token)
        response = redirect("events:invitation", token)
        if not guest_links.bind(request, response, guest):
            return _other_phone(request, guest)
        return response

    access = _access(request, token)
    if access is None:
        return _refused(request, _guest(token))
    guest, event = access.guest, access.event
    return render(
        request,
        "events/guest/invitation.html",
        {
            "event": event,
            "guest": guest,
            "preview": access.preview,
            "ceremonies": guest.ceremonies.all(),
            "first": event.first_ceremony,
            "form": None if guest.status != Guest.Status.PENDING else GuestReplyForm(event=event),
            "replies_closed": event.replies_closed,
            "gallery_open": event.plan.gallery and event.gallery_enabled and event.gallery_published,
            # Garde la page et le carton sur le téléphone, pour le jour J sans réseau.
            "register_sw": not access.preview,
        },
    )


@never_cache
def reply(request, token):
    access = _access(request, token)
    if access is None:
        return _refused(request, _guest(token))
    guest, event = access.guest, access.event
    if event.replies_closed and not access.preview:
        messages.info(request, REPLIES_CLOSED)
        return redirect("events:invitation", token)
    initial = {
        "companions": guest.companions,
        "menu": guest.menu,
        "attending": "non" if guest.status == Guest.Status.DECLINED else "oui",
    }
    form = GuestReplyForm(request.POST or None, event=event, initial=initial)
    if request.method == "POST":
        if access.preview:
            messages.info(request, "Aperçu organisateur : la réponse de l'invité n'a pas été modifiée.")
            return redirect("events:invitation", token)
        if form.is_valid():
            error = save_reply(guest, form.cleaned_data)
            if error:
                form.add_error(None, error)
            else:
                return redirect("events:invitation", token)
    return render(request, "events/guest/reply.html", {"event": event, "guest": guest, "form": form})


def card_file(request, token, fmt):
    access = _access(request, token)
    if access is None or access.guest.status != Guest.Status.CONFIRMED:
        raise Http404
    return card_response(access.guest, fmt)


@never_cache
def gallery(request, token):
    from gallery.views import gallery_page

    access = _access(request, token)
    if access is None:
        return _refused(request, _guest(token))
    event = access.event
    if not (event.plan.gallery and event.gallery_enabled):
        raise Http404
    if access.guest.status != Guest.Status.CONFIRMED and not access.preview:
        raise Http404
    if not event.gallery_published:
        return render(request, "gallery/not_yet.html", {"event": event, "back": access.guest.get_absolute_url()})
    return gallery_page(request, event, back=access.guest.get_absolute_url())


# --- Lien commun : l'invité entre son numéro --------------------------------

REPLIES_CLOSED = "Les réponses sont closes. Pour tout changement, contactez les organisateurs."
JOIN_KEY = "join"
NOT_ON_LIST = (
    "Ce numéro n'est pas sur la liste des invités. Vérifiez-le, ou contactez les organisateurs : "
    "ils peuvent vous ajouter."
)
ALREADY_TAKEN = (
    "Le carton de ce numéro a déjà été ouvert sur un autre téléphone. Si c'est bien le vôtre, "
    "demandez aux organisateurs de vous renvoyer votre invitation."
)
MOVED = "Votre carton est maintenant sur ce téléphone."
MOVED_QR = " Son QR code a changé : seul celui-ci fait entrer."

SMS_CODE = "votre code pour recevoir votre carton"


def _shared_event(request, token):
    event = get_object_or_404(Event.objects.select_related("plan"), share_token=token)
    if event.status == Event.Status.PUBLISHED or _organizer_preview(request, event):
        return event
    raise Http404


def _open_guest(request, guest, force=False):
    """Lie le carton à ce téléphone et ouvre la page de l'invité ; refus si
    un autre téléphone l'a pris entre-temps (sauf force, après un code SMS)."""
    response = redirect("events:invitation", guest.link_token)
    if guest_links.bind(request, response, guest, force=force):
        return response
    return None


@never_cache
def join(request, token):
    event = _shared_event(request, token)
    preview = _organizer_preview(request, event)
    if not preview and request.method == "GET":
        # Carton déjà ouvert sur ce téléphone : on y va directement.
        mine = guest_links.guest_on_this_device(request, event)
        if mine:
            return redirect("events:invitation", mine.link_token)
    form = GuestJoinForm(request.POST or None)
    if request.method == "POST" and not preview and form.is_valid():
        ip = limits.client_ip(request)
        if guest_links.join_blocked(event, ip):
            form.add_error(None, guest_links.JOIN_BLOCKED)
        else:
            phone = form.cleaned_data["phone"]
            guest = event.guests.filter(phone=phone).first()
            if guest is None:
                guest_links.record_join_failure(event, ip)
                # Tapé sans indicatif, un numéro étranger est lu comme
                # ivoirien : on rappelle comment l'écrire.
                raw = request.POST.get("phone", "").strip()
                foreign_hint = "" if raw.startswith(("+", "00")) else " " + FOREIGN_HINT
                form.add_error("phone", NOT_ON_LIST + foreign_hint)
            elif guest_links.is_bound_here(request, guest):
                return redirect("events:invitation", guest.link_token)
            elif guest.device_hash and not sends_sms(event):
                guest_links.record_join_failure(event, ip)
                form.add_error("phone", ALREADY_TAKEN)
            elif sends_sms(event):
                # Formules avec SMS : le numéro est vérifié par un code, pour
                # que personne ne prenne le carton d'un autre invité. Le code
                # prouve que le numéro est le sien : un carton déjà ouvert
                # ailleurs (autre navigateur, nouveau téléphone) vient ici.
                status = issue_code(request, phone, SMS_CODE, PhoneCode.Purpose.GUEST, event)
                if status in (limits.OK, limits.TOO_SOON):
                    request.session[JOIN_KEY] = {"event": event.pk, "guest": guest.pk}
                    if status == limits.TOO_SOON:
                        messages.info(request, limits.MESSAGES[status])
                    return redirect("events:join_verify", token)
                form.add_error("phone", limits.MESSAGES[status])
            else:
                response = _open_guest(request, guest)
                if response:
                    return response
                form.add_error("phone", ALREADY_TAKEN)
    return render(
        request,
        "events/guest/join.html",
        {"event": event, "form": form, "preview": preview, "sends_sms": sends_sms(event)},
    )


def _pending_guest(request, event):
    pending = request.session.get(JOIN_KEY) or {}
    if pending.get("event") != event.pk:
        return None
    return Guest.objects.filter(pk=pending.get("guest"), event=event).exclude(phone="").first()


@never_cache
def join_verify(request, token):
    event = _shared_event(request, token)
    guest = _pending_guest(request, event)
    if guest is None:
        return redirect("events:join", token)
    form = CodeForm(request.POST or None)
    ip = limits.client_ip(request)
    if request.method == "POST" and form.is_valid():
        if guest_links.join_blocked(event, ip):
            form.add_error(None, guest_links.JOIN_BLOCKED)
        elif PhoneCode.verify(guest.phone, form.cleaned_data["code"], PhoneCode.Purpose.GUEST):
            request.session.pop(JOIN_KEY, None)
            moved = bool(guest.device_hash) and not guest_links.is_bound_here(request, guest)
            response = _open_guest(request, guest, force=True)
            if moved:
                if event.plan.qr_codes:
                    # Le carton resté sur l'autre téléphone ne doit plus
                    # faire entrer personne : nouveau QR code.
                    guest.new_qr()
                messages.info(request, MOVED + (MOVED_QR if event.plan.qr_codes else ""))
            return response
        else:
            # Codes faux : comptés avec les numéros refusés du lien commun,
            # pour arrêter qui s'acharne sur le numéro d'un invité.
            guest_links.record_join_failure(event, ip)
            form.add_error("code", limits.wrong_code_message(guest.phone, PhoneCode.Purpose.GUEST))
    return render(request, "events/guest/join_verify.html", {"event": event, "form": form, "phone": guest.phone})


@require_POST
def join_resend(request, token):
    event = _shared_event(request, token)
    guest = _pending_guest(request, event)
    if guest is None:
        return redirect("events:join", token)
    status = issue_code(request, guest.phone, SMS_CODE, PhoneCode.Purpose.GUEST, event)
    if status == limits.OK:
        messages.success(request, "Nouveau code envoyé.")
    else:
        messages.info(request, limits.MESSAGES[status])
    return redirect("events:join_verify", token)


def preview(request, slug):
    """Ancienne page publique de l'événement : il n'y en a plus. Un
    organisateur y retrouve l'aperçu de la page d'un invité ; pour les
    autres, elle n'existe pas."""
    event = get_object_or_404(Event, slug=slug)
    if not _organizer_preview(request, event):
        raise Http404
    sample = Guest(event=event, name="Awa Koné", status=Guest.Status.CONFIRMED, link_token="apercu")
    return render(
        request,
        "events/guest/invitation.html",
        {
            "event": event,
            "guest": sample,
            "preview": True,
            "sample": True,
            "ceremonies": event.ceremonies.all(),
            "first": event.first_ceremony,
            "form": None,
            "gallery_open": False,
        },
    )


def cover(request, slug):
    """Photo de couverture : pour l'équipe et les invités dont le lien est
    ouvert sur ce téléphone."""
    event = get_object_or_404(Event, slug=slug)
    allowed = _organizer_preview(request, event) or (
        event.status == Event.Status.PUBLISHED and guest_links.guest_on_this_device(request, event)
    )
    if not allowed or not event.cover:
        raise Http404
    resp = private_file_response(event.cover)
    resp["Cache-Control"] = "private, max-age=3600"
    return resp
