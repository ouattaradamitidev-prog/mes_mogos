"""Côté invité : page de l'événement, inscription, carton."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from accounts import limits
from accounts.views import send_login_code

from .forms import GuestRegistrationForm
from .models import Ceremony, Event, Guest
from .permissions import MANAGE, guest_for, roles_for
from .services import notify_registration, register_guest
from .views_organizer import card_response

PENDING_KEY = "pending_registration"


def _visible_event(request, slug):
    event = get_object_or_404(Event.objects.select_related("plan", "card_template"), slug=slug)
    if event.status == Event.Status.PUBLISHED:
        return event
    if event.status == Event.Status.DRAFT and (roles_for(request.user, event) & MANAGE or request.user.is_superuser):
        return event  # aperçu pour les organisateurs
    raise Http404


def public_page(request, slug):
    event = _visible_event(request, slug)
    guest = guest_for(request.user, event)
    return render(
        request,
        "events/public.html",
        {
            "event": event,
            "guest": guest,
            "ceremonies": event.ceremonies.all(),
            "is_preview": event.status != Event.Status.PUBLISHED,
            "first": event.first_ceremony,
        },
    )


def register(request, slug):
    event = _visible_event(request, slug)
    guest = guest_for(request.user, event)
    initial = {}
    if guest:
        initial = {
            "name": guest.name,
            "companions": guest.companions,
            "menu": guest.menu,
            "attending": "non" if guest.status == Guest.Status.DECLINED else "oui",
            "ceremonies": list(guest.ceremonies.values_list("pk", flat=True)),
        }
    elif request.user.is_authenticated:
        initial = {"name": request.user.name}
    form = GuestRegistrationForm(request.POST or None, event=event, guest=guest, user=request.user, initial=initial)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if request.user.is_authenticated:
            guest, error = register_guest(event, request.user, data)
            if error:
                form.add_error(None, error)
            else:
                notify_registration(request, guest)
                return redirect("events:my_card", slug)
        else:
            phone = data["phone"]
            # Mode « sur liste » : on ne dit PAS ici si le numéro est invité
            # (sinon n'importe qui pourrait tester des numéros). Le code part
            # dans tous les cas ; seul le titulaire du numéro, une fois le
            # code saisi, apprend s'il est sur la liste (register_finish).
            if (status := send_login_code(request, phone)) not in (limits.OK, limits.TOO_SOON):
                form.add_error("phone", limits.MESSAGES[status])
            else:
                request.session[PENDING_KEY] = {
                    "event": event.pk,
                    "phone": phone,
                    "name": data["name"],
                    "attending": data["attending"],
                    "companions": data["companions"],
                    "menu": data.get("menu", ""),
                    "ceremonies": [c.pk for c in data.get("ceremonies") or []],
                }
                request.session["pending_name"] = data["name"]
                request.session["login_next"] = reverse("events:register_finish", args=[slug])
                if status == limits.TOO_SOON:
                    messages.info(request, "Un code vient déjà de vous être envoyé.")
                return redirect("accounts:verify")

    return render(request, "events/register.html", {"event": event, "form": form, "guest": guest})


@login_required
def register_finish(request, slug):
    event = _visible_event(request, slug)
    pending = request.session.pop(PENDING_KEY, None)
    if not pending or pending.get("event") != event.pk or pending.get("phone") != request.user.phone:
        return redirect("events:register", slug)
    data = dict(pending)
    data["ceremonies"] = list(Ceremony.objects.filter(event=event, pk__in=pending["ceremonies"]))
    guest, error = register_guest(event, request.user, data)
    if error:
        messages.error(request, error)
        return redirect("events:public", slug)
    notify_registration(request, guest)
    return redirect("events:my_card", slug)


@login_required
def my_invitations(request):
    """Espace invité : les événements auxquels l'utilisateur est inscrit."""
    invitations = (
        Guest.objects.filter(user=request.user)
        .exclude(event__status=Event.Status.ARCHIVED)
        .select_related("event")
        .order_by("-event__created_at")
    )
    return render(request, "events/my_invitations.html", {"invitations": invitations})


@login_required
def my_card(request, slug):
    event = _visible_event(request, slug)
    guest = guest_for(request.user, event)
    if guest is None:
        return redirect("events:register", slug)
    return render(
        request,
        "events/my_card.html",
        {"event": event, "guest": guest, "ceremonies": guest.ceremonies.all()},
    )


@login_required
def my_card_file(request, slug, fmt):
    event = _visible_event(request, slug)
    guest = guest_for(request.user, event)
    if guest is None or guest.status != Guest.Status.CONFIRMED:
        raise Http404
    return card_response(guest, fmt)


def cover(request, slug):
    event = _visible_event(request, slug)
    if not event.cover:
        raise Http404
    resp = FileResponse(event.cover.open("rb"))
    resp["Cache-Control"] = "public, max-age=3600"
    return resp
