"""Espace organisateur : création, invités, cérémonies, membres, formule."""

import io
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts import limits
from accounts.email_check import send_email_code
from accounts.phone import normalize_phone

from . import cards, guest_links
from .forms import (
    BulkGuestForm,
    CardPlacementForm,
    CustomCardUploadForm,
    CeremonyForm,
    EventCreateForm,
    EventSettingsForm,
    MemberInviteForm,
    OrganizerGuestForm,
)
from .models import Ceremony, Event, EventMember, Guest, GuestCeremony, MemberInvite, Payment, Plan, new_link_token
from .permissions import MANAGE, OWNER, PAY, PHOTOGRAPHER, SCAN, events_for, get_event_for_role, roles_by_event, roles_for
from .retention import archive_event
from .services import absolute, create_event, lock_event, sends_sms


@login_required
def dashboard(request):
    """Tableau de bord : les événements que l'on organise, photographie ou
    contrôle. Les invités, eux, n'ont pas de compte."""
    events = events_for(request.user).select_related("plan").annotate(
        n_confirmed=Count("guests", filter=Q(guests__status=Guest.Status.CONFIRMED))
    )
    events = list(events)
    roles = roles_by_event(request.user, events)  # une requête, pas une par événement
    rows = [(e, roles[e.pk]) for e in events]
    return render(request, "events/dashboard.html", {"rows": rows})


@login_required
def event_create(request):
    form = EventCreateForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save_profile()
            event = create_event(request.user, form.event_data())
        messages.success(request, "Événement créé. Vérifiez les cérémonies proposées, puis partagez le lien.")
        user = request.user
        if user.email and not user.email_verified and send_email_code(request, user, user.email) == limits.OK:
            messages.info(
                request,
                format_html(
                    'Un code a été envoyé à {} : <a href="{}">confirmez votre adresse e-mail</a>.',
                    user.email,
                    reverse("accounts:email"),
                ),
            )
        return redirect("events:ceremonies", event.slug)
    return render(request, "events/event_create.html", {"form": form})


@login_required
def event_overview(request, slug):
    event = get_event_for_role(request, slug, MANAGE | SCAN | {PHOTOGRAPHER})
    roles = roles_for(request.user, event)
    if not roles & MANAGE and not request.user.is_superuser:
        if PHOTOGRAPHER in roles:
            return redirect("gallery:upload", slug)
        return redirect("events:scan", slug)

    totals = event.guests.aggregate(
        confirmed=Count("id", filter=Q(status=Guest.Status.CONFIRMED)),
        pending=Count("id", filter=Q(status=Guest.Status.PENDING)),
        declined=Count("id", filter=Q(status=Guest.Status.DECLINED)),
    )
    per_ceremony = []
    for c in event.ceremonies.all():
        links = GuestCeremony.objects.filter(ceremony=c, guest__status=Guest.Status.CONFIRMED)
        agg = links.aggregate(n=Count("id"), comp=Sum("guest__companions"), arrived=Count("id", filter=Q(arrived_at__isnull=False)))
        per_ceremony.append({"ceremony": c, "guests": agg["n"], "people": (agg["n"] or 0) + (agg["comp"] or 0), "arrived": agg["arrived"]})

    links = event.guests.aggregate(
        total=Count("id"), opened=Count("id", filter=~Q(device_hash="")), no_phone=Count("id", filter=Q(phone=""))
    )
    share_url = absolute(request, reverse("events:join", args=[event.share_token]))
    return render(
        request,
        "events/overview.html",
        {
            "event": event,
            "roles": roles,
            "totals": totals,
            "headcount": event.confirmed_headcount(),
            "per_ceremony": per_ceremony,
            "links": links,
            "share_url": share_url,
            "share_whatsapp": "https://wa.me/?text=" + quote(guest_links.share_text(event, share_url)),
        },
    )


@login_required
def event_settings(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    old_cover = event.cover.name if event.cover else None
    form = EventSettingsForm(request.POST or None, request.FILES or None, instance=event)
    if request.method == "POST" and form.is_valid():
        event = form.save()
        if old_cover and old_cover != (event.cover.name if event.cover else None):
            event.cover.storage.delete(old_cover)  # ancienne couverture remplacée ou retirée
        messages.success(request, "Réglages enregistrés.")
        return redirect("events:settings", event.slug)
    return render(request, "events/settings.html", {"event": event, "form": form})


@login_required
@require_POST
def event_publish(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    if not event.ceremonies.exists():
        messages.error(request, "Ajoutez au moins une cérémonie avant de publier.")
    else:
        event.status = Event.Status.PUBLISHED if event.status != Event.Status.PUBLISHED else Event.Status.DRAFT
        event.save(update_fields=["status"])
        messages.success(request, "Page publiée." if event.status == Event.Status.PUBLISHED else "Page repassée en brouillon.")
    return redirect("events:overview", slug)


@login_required
@require_POST
def event_delete(request, slug):
    event = get_event_for_role(request, slug, PAY)
    if request.POST.get("confirm") != event.slug:
        messages.error(request, "Tapez l'adresse de l'événement pour confirmer la suppression.")
        return redirect("events:settings", slug)
    if event.payments.filter(status=Payment.Status.PAID).exists():
        # Les paiements restent (obligations comptables) ; tout le reste est
        # effacé ou anonymisé comme à la fin de la durée de conservation.
        archive_event(event)
        messages.success(
            request,
            "Événement archivé : photos et données des invités supprimées. Seul le paiement est conservé.",
        )
    else:
        event.delete()
        messages.success(request, "Événement supprimé.")
    return redirect("events:dashboard")


# --- Carton personnel envoyé par l'organisateur ---------------------------


@login_required
def card_design(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    upload_form = CustomCardUploadForm(instance=event)
    placement_form = CardPlacementForm(instance=event)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "upload":
            old = event.custom_card.name if event.custom_card else None
            upload_form = CustomCardUploadForm(request.POST, request.FILES, instance=event)
            if upload_form.is_valid():
                upload_form.save()
                if old and old != event.custom_card.name:
                    event.custom_card.storage.delete(old)
                messages.success(request, "Carton envoyé. Placez maintenant le QR code, puis enregistrez.")
                return redirect("events:card_design", slug)
        elif action == "place":
            placement_form = CardPlacementForm(request.POST, instance=event)
            if placement_form.is_valid():
                placement_form.save()
                messages.success(request, "Placement enregistré. Vérifiez l'aperçu ci-dessous.")
                return redirect("events:card_design", slug)
        elif action == "remove" and event.custom_card:
            event.custom_card.delete(save=True)
            messages.success(request, "Votre carton a été retiré : le modèle choisi est de nouveau utilisé.")
            return redirect("events:card_design", slug)
    return render(
        request,
        "events/card_design.html",
        {"event": event, "upload_form": upload_form, "placement_form": placement_form, "v": int(timezone.now().timestamp())},
    )


@login_required
def custom_card_image(request, slug):
    """L'image envoyée, telle quelle, pour l'éditeur de placement."""
    event = get_event_for_role(request, slug, MANAGE)
    if not event.custom_card:
        raise Http404
    resp = HttpResponse(cards.to_png(cards.load_custom_card(event)), content_type="image/png")
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
def card_preview(request, slug):
    """Aperçu du carton final avec un invité fictif."""
    event = get_event_for_role(request, slug, MANAGE)
    sample = Guest(event=event, name="Awa Koné", companions=1, qr_token="apercu-exemple")
    img = cards.render_card(sample, ceremonies=list(event.ceremonies.all()[:2]))
    resp = HttpResponse(cards.to_png(img), content_type="image/png")
    resp["Cache-Control"] = "private, no-store"
    return resp


# --- Cérémonies -----------------------------------------------------------


@login_required
def ceremonies(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    limit = event.plan.max_ceremonies
    can_add = limit is None or event.ceremonies.count() < limit
    form = CeremonyForm(request.POST or None, initial={"order": event.ceremonies.count()})
    if request.method == "POST":
        if not can_add:
            messages.error(request, "Votre formule ne permet pas d'autres cérémonies.")
            return redirect("events:ceremonies", slug)
        if form.is_valid():
            ceremony = form.save(commit=False)
            ceremony.event = event
            ceremony.save()
            messages.success(request, f"Cérémonie « {ceremony.name} » ajoutée.")
            return redirect("events:ceremonies", slug)
    return render(request, "events/ceremonies.html", {"event": event, "form": form, "can_add": can_add})


@login_required
def ceremony_edit(request, slug, pk):
    event = get_event_for_role(request, slug, MANAGE)
    ceremony = get_object_or_404(Ceremony, pk=pk, event=event)
    form = CeremonyForm(request.POST or None, instance=ceremony)
    if request.method == "POST":
        if "delete" in request.POST:
            ceremony.delete()
            messages.success(request, "Cérémonie supprimée.")
            return redirect("events:ceremonies", slug)
        if form.is_valid():
            form.save()
            messages.success(request, "Cérémonie enregistrée.")
            return redirect("events:ceremonies", slug)
    return render(request, "events/ceremony_edit.html", {"event": event, "form": form, "ceremony": ceremony})


# --- Invités --------------------------------------------------------------


@login_required
def guests(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    qs = event.guests.prefetch_related("ceremonies")
    status = request.GET.get("statut")
    if status in Guest.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q))
    kinds = dict(guest_links.MESSAGES)
    if not (event.plan.gallery and event.gallery_enabled and event.gallery_published):
        kinds.pop("photos")
    kind = request.GET.get("message")
    kind = kind if kind in kinds else "invitation"
    rows = []
    for g in qs:
        url = absolute(request, reverse("events:guest_gallery", args=[g.link_token]) if kind == "photos" else g.get_absolute_url())
        rows.append((g, url, guest_links.whatsapp_url(g, guest_links.message_text(kind, g, url))))
    template = "events/_guest_rows.html" if request.headers.get("HX-Request") else "events/guests.html"
    context = {
        "event": event,
        "rows": rows,
        "status": status,
        "q": q,
        "statuses": Guest.Status.choices,
        "kinds": kinds.items(),
        "kind": kind,
        "sends_sms": sends_sms(event),
        "no_phone": event.guests.filter(phone="").count() if sends_sms(event) else 0,
    }
    return render(request, template, context)


@login_required
def guest_edit(request, slug, pk=None):
    event = get_event_for_role(request, slug, MANAGE)
    guest = get_object_or_404(Guest, pk=pk, event=event) if pk else None
    form = OrganizerGuestForm(request.POST or None, instance=guest, event=event)
    if request.method == "POST":
        if guest and "delete" in request.POST:
            guest.delete()
            messages.success(request, "Invité retiré.")
            return redirect("events:guests", slug)
        # Validation (limite d'invités) et enregistrement sous le verrou de
        # l'événement, comme pour les réponses des invités.
        with transaction.atomic():
            lock_event(event)
            saved = False
            if form.is_valid():
                if guest is None and event.guest_list_full():
                    form.add_error(None, f"Liste pleine : {event.guest_list_cap()} personnes au plus avec la formule {event.plan.name}.")
                else:
                    saved = form.save()
        if saved:
            messages.success(request, "Invité enregistré.")
            return redirect("events:guests", slug)
    link = absolute(request, guest.get_absolute_url()) if guest else None
    return render(request, "events/guest_edit.html", {"event": event, "form": form, "guest": guest, "link": link})


@login_required
@require_POST
def share_link_replace(request, slug):
    """Nouveau lien commun : l'ancien ne mène plus nulle part. Les cartons
    déjà ouverts restent valables (ils ont leur propre lien)."""
    event = get_event_for_role(request, slug, MANAGE)
    event.share_token = new_link_token()
    event.save(update_fields=["share_token"])
    messages.success(request, "Nouveau lien commun créé : l'ancien ne marche plus. Partagez le nouveau.")
    return redirect("events:overview", slug)


@login_required
@require_POST
def guest_link(request, slug, pk):
    """Autoriser un autre téléphone (même lien) ou remplacer le lien."""
    event = get_event_for_role(request, slug, MANAGE)
    guest = get_object_or_404(Guest, pk=pk, event=event)
    if request.POST.get("action") == "remplacer":
        guest.replace_link()
        messages.success(request, f"Nouveau lien créé pour {guest.name} : l'ancien lien et l'ancien carton ne valent plus rien. Envoyez-lui le nouveau.")
    else:
        guest.release_device()
        qr = " Son ancien carton ne fera plus entrer : il a un nouveau QR code." if event.plan.qr_codes else ""
        messages.success(
            request, f"Le lien de {guest.name} pourra être ouvert sur un autre téléphone (le prochain qui l'ouvre).{qr}"
        )
    return redirect("events:guest_edit", slug, pk)


def _import_guests(event, text, name_max):
    """Ajoute les invités collés (« Nom, numéro » par ligne, numéro
    facultatif) en une seule transaction : tout ou rien, quelques requêtes
    au lieu de 6 par ligne. Renvoie (nombre ajouté, messages d'erreur par
    ligne)."""
    errors, rows = [], []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        name, comma, phone = line.rpartition(",")
        if not comma:
            name, phone = line, ""
        name, phone = name.strip(), phone.strip()
        if len(name) > name_max:
            # Sans ce contrôle, PostgreSQL refuserait l'enregistrement.
            errors.append(f"Ligne {n} : nom trop long ({name_max} caractères au plus)")
            continue
        if phone:
            try:
                phone = normalize_phone(phone)
            except ValidationError as exc:
                errors.append(f"Ligne {n} : {exc.messages[0]}")
                continue
        if not (name or phone):
            continue
        rows.append((n, name or phone, phone))

    with transaction.atomic():
        lock_event(event)  # comme les réponses : la limite ne peut pas être dépassée à deux
        known = set(event.guests.exclude(phone="").values_list("phone", flat=True))
        cap = event.guest_list_cap()
        room = None if cap is None else max(cap - event.guests.count(), 0)
        new = []
        for n, name, phone in rows:
            if phone and phone in known:
                errors.append(f"Ligne {n} : numéro déjà dans la liste")
                continue
            if room is not None and len(new) >= room:
                errors.insert(0, f"Liste pleine ({cap} personnes au plus avec la formule {event.plan.name}) : import arrêté à la ligne {n}.")
                break
            if phone:
                known.add(phone)
            new.append(Guest(event=event, name=name, phone=phone))
        guests = Guest.objects.bulk_create(new, batch_size=500)
        ceremonies = list(event.ceremonies.all())
        GuestCeremony.objects.bulk_create(
            [GuestCeremony(guest=g, ceremony=c) for g in guests for c in ceremonies], batch_size=1000
        )
    return len(guests), errors


@login_required
def guests_bulk(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    form = BulkGuestForm(request.POST or None)
    name_max = Guest._meta.get_field("name").max_length
    if request.method == "POST" and form.is_valid():
        created, errors = _import_guests(event, form.cleaned_data["lines"], name_max)
        messages.success(request, f"{created} invité(s) ajouté(s), conviés à toutes les cérémonies. Ajustez-les au besoin.")
        no_phone = event.guests.filter(phone="").count()
        if no_phone:
            messages.warning(
                request,
                f"{no_phone} invité(s) sans numéro : ils ne pourront pas recevoir leur carton par le lien commun. "
                "Ajoutez leur numéro, ou envoyez-leur leur lien personnel.",
            )
        for err in errors[:10]:
            messages.warning(request, err)
        return redirect("events:guests", slug)
    return render(request, "events/guests_bulk.html", {"event": event, "form": form})


# Un texte saisi par un invité (son nom, son menu) qui commence par l'un de
# ces caractères serait lu comme une formule par Excel ou LibreOffice :
# lien piégé, envoi des données ailleurs. On force ces cellules en texte.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _as_plain_text(cells):
    for cell in cells:
        if isinstance(cell.value, str) and cell.value.startswith(FORMULA_PREFIXES):
            cell.data_type = "s"


@login_required
def guests_export(request, slug):
    from openpyxl import Workbook

    event = get_event_for_role(request, slug, MANAGE)
    ceremonies = list(event.ceremonies.all())
    wb = Workbook()
    ws = wb.active
    ws.title = "Invités"
    ws.append(
        ["Nom", "Téléphone", "Statut", "Accompagnants", "Places", "Menu", "Table", "Lien personnel", "Lien ouvert"]
        + [c.name for c in ceremonies]
    )
    _as_plain_text(ws[1])  # noms de cérémonies saisis par l'organisateur
    links = {}
    for link in GuestCeremony.objects.filter(guest__event=event):
        links[(link.guest_id, link.ceremony_id)] = link
    for g in event.guests.all():
        row = [
            g.name, g.phone, g.get_status_display(), g.companions, g.seats, g.menu, g.table,
            absolute(request, g.get_absolute_url()),
            timezone.localtime(g.opened_at).strftime("%d/%m/%Y %H:%M") if g.opened_at else "Non",
        ]
        for c in ceremonies:
            link = links.get((g.id, c.id))
            row.append("" if not link else ("Arrivé " + timezone.localtime(link.arrived_at).strftime("%H:%M") if link.arrived_at else "Invité"))
        ws.append(row)
        _as_plain_text(ws[ws.max_row])
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="invites-{event.slug}.xlsx"'
    return resp


@login_required
def guest_card(request, slug, pk, fmt):
    event = get_event_for_role(request, slug, MANAGE)
    guest = get_object_or_404(Guest, pk=pk, event=event)
    return card_response(guest, fmt)


def card_response(guest, fmt):
    if fmt == "pdf":
        resp = HttpResponse(cards.card_pdf(guest), content_type="application/pdf")
    elif fmt == "png":
        resp = HttpResponse(cards.card_png(guest), content_type="image/png")
    else:
        raise Http404
    resp["Content-Disposition"] = f'attachment; filename="carton-{guest.event.slug}-{guest.pk}.{fmt}"'
    resp["Cache-Control"] = "private, no-store"
    return resp


# --- Membres : co-organisateurs, photographe, contrôleurs ------------------


@login_required
def members(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    # Seul l'organisateur principal nomme les co-organisateurs.
    is_owner = OWNER in roles_for(request.user, event) or request.user.is_superuser
    form = MemberInviteForm(request.POST or None, plan=event.plan, can_name_coorganizers=is_owner)
    if request.method == "POST":
        if "revoke" in request.POST:
            # Annuler un lien pas encore utilisé (envoyé à la mauvaise personne…).
            MemberInvite.objects.filter(pk=request.POST["revoke"], event=event, used_at__isnull=True).delete()
            messages.success(request, "Lien annulé : il ne fonctionne plus.")
            return redirect("events:members", slug)
        if "remove" in request.POST:
            member = get_object_or_404(EventMember, pk=request.POST["remove"], event=event)
            if member.role == EventMember.Role.COORGANIZER and not is_owner:
                messages.error(request, "Seul l'organisateur principal peut retirer un co-organisateur.")
            else:
                member.delete()
                messages.success(request, "Accès retiré.")
            return redirect("events:members", slug)
        if form.is_valid():
            MemberInvite.objects.create(event=event, role=form.cleaned_data["role"], created_by=request.user)
            messages.success(request, "Lien créé. Envoyez-le à la personne concernée ; il ne sert qu'une fois.")
            return redirect("events:members", slug)
    pending = event.member_invites.filter(
        used_at__isnull=True, created_at__gt=timezone.now() - timedelta(days=MemberInvite.VALID_DAYS)
    )
    invites = [(inv, absolute(request, inv.get_absolute_url())) for inv in pending.order_by("-created_at")]
    return render(
        request,
        "events/members.html",
        {"event": event, "form": form, "members": event.members.select_related("user"), "invites": invites},
    )


@login_required
def accept_invite(request, token):
    invite = get_object_or_404(MemberInvite.objects.select_related("event"), token=token)
    if invite.used_at and invite.used_by_id != request.user.id:
        messages.error(request, "Ce lien a déjà été utilisé.")
        return redirect("events:dashboard")
    if not invite.used_at and invite.expired:
        messages.error(request, "Ce lien a expiré. Demandez-en un nouveau à l'organisateur.")
        return redirect("events:dashboard")
    if not invite.event.plan.allows_role(invite.role):
        messages.error(request, "Ce rôle n'est pas inclus dans la formule de cet événement.")
        return redirect("events:dashboard")
    if invite.role == EventMember.Role.COORGANIZER and invite.created_by_id != invite.event.owner_id:
        # Lien créé par un co-organisateur avant que ce rôle soit réservé au
        # propriétaire : refusé.
        messages.error(request, "Seul l'organisateur principal peut nommer un co-organisateur.")
        return redirect("events:dashboard")
    if invite.event.status == Event.Status.ARCHIVED:
        messages.error(request, "Cet événement est archivé.")
        return redirect("events:dashboard")
    if request.method == "POST":
        with transaction.atomic():
            # Pris en une seule opération : si deux personnes valident le même
            # lien au même instant, une seule l'obtient.
            taken = MemberInvite.objects.filter(pk=invite.pk, used_at__isnull=True).update(
                used_by=request.user, used_at=timezone.now()
            )
            if not taken and not MemberInvite.objects.filter(pk=invite.pk, used_by=request.user).exists():
                messages.error(request, "Ce lien a déjà été utilisé.")
                return redirect("events:dashboard")
            EventMember.objects.get_or_create(event=invite.event, user=request.user, role=invite.role)
        messages.success(request, f"Vous êtes maintenant {invite.get_role_display().lower()} de « {invite.event.title} ».")
        return redirect("events:overview", invite.event.slug)
    return render(request, "events/accept_invite.html", {"invite": invite})


# --- Formule et paiement --------------------------------------------------


@login_required
def plans(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    can_pay = OWNER in roles_for(request.user, event)
    refunds = [p for p in event.payments.filter(refund_amount__gt=0, refunded_at__isnull=True)] if can_pay else []
    return render(
        request,
        "events/plans.html",
        {"event": event, "plans": Plan.objects.all(), "can_pay": can_pay, "refunds": refunds},
    )


@login_required
@require_POST
def pay(request, slug, code):
    from .payments import cancel_payment, start_payment

    event = get_event_for_role(request, slug, PAY)
    plan = get_object_or_404(Plan, code=code)
    with transaction.atomic():
        event = Event.objects.select_for_update().select_related("plan").get(pk=event.pk)
        if plan.price <= event.plan.price:
            messages.info(request, "Vous avez déjà cette formule ou une formule supérieure.")
            return redirect("events:plans", slug)
        # Un seul paiement en cours par événement : le précédent (onglet
        # abandonné, autre formule) est annulé avant d'en ouvrir un nouveau.
        superseded = list(event.payments.filter(status=Payment.Status.PENDING))
        event.payments.filter(pk__in=[p.pk for p in superseded]).update(status=Payment.Status.CANCELLED)
        payment = Payment.objects.create(event=event, plan=plan, payer=request.user, amount=plan.price - event.plan.price)
    for old in superseded:
        cancel_payment(old)
    return redirect(start_payment(request, payment))


@login_required
def payment_return(request, reference):
    payment = get_object_or_404(Payment, reference=reference, payer=request.user)
    if payment.status == Payment.Status.PAID and payment.refund_pending:
        messages.warning(
            request,
            f"Paiement reçu, mais vous aviez déjà payé : {payment.refund_amount} FCFA vous seront remboursés.",
        )
    elif payment.status == Payment.Status.PAID:
        messages.success(request, f"Paiement reçu : formule {payment.plan.name} activée.")
    elif payment.status == Payment.Status.FAILED:
        messages.error(request, "Le paiement n'a pas abouti.")
    else:
        messages.info(request, "Paiement en cours de confirmation. Rechargez la page dans un instant.")
    return redirect("events:plans", payment.event.slug)


def home(request):
    return render(request, "landing.html", {"plans": Plan.objects.all()})


def legal(request):
    return render(
        request,
        "legal.html",
        {
            "retention_months": settings.EVENT_RETENTION_MONTHS,
            "undated_retention_months": settings.UNDATED_EVENT_RETENTION_MONTHS,
        },
    )

