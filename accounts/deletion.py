"""Suppression du compte (droit à l'effacement) et comptes inactifs.

Le compte n'est pas effacé de la base mais anonymisé : les paiements doivent
être conservés pour la comptabilité et les événements archivés gardent leur
propriétaire. Toutes les données personnelles sont retirées : numéro, nom,
e-mail, entreprise, inscriptions aux événements à venir, rôles d'équipe,
codes. Le compte ne peut plus se connecter et ses sessions sont fermées.
"""

from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone

from .forms import CurrentPhoneForm
from .models import PhoneCode, User


class DeleteAccountForm(CurrentPhoneForm):
    confirm = forms.BooleanField(
        label="Je comprends que mon compte, mes inscriptions et mes cartons seront supprimés définitivement."
    )


def blocking_events(user):
    """Événements qui empêchent la suppression : ceux que l'utilisateur
    organise et qui ne sont pas encore archivés."""
    from events.models import Event

    return user.owned_events.exclude(status=Event.Status.ARCHIVED)


@transaction.atomic
def anonymize_user(user):
    from events.models import Event, EventMember, Guest

    # Inscriptions aux événements en cours : retirées des listes (les
    # événements archivés ont déjà été anonymisés par purge_expired).
    Guest.objects.filter(user=user).exclude(event__status=Event.Status.ARCHIVED).delete()
    Guest.objects.filter(user=user).update(user=None)
    EventMember.objects.filter(user=user).delete()
    PhoneCode.objects.filter(phone=user.phone).delete()
    user.phone = f"supprime-{user.pk}"
    user.name = ""
    user.email = ""
    user.company = ""
    user.email_verified_at = None
    user.terms_accepted_at = None
    user.is_active = False
    user.set_unusable_password()
    user.save()
    user.end_other_sessions()


@login_required
def delete_account(request):
    user = request.user
    if user.is_staff:
        messages.error(request, "Les comptes de l'équipe se suppriment depuis l'administration.")
        return redirect(settings.LOGIN_REDIRECT_URL)
    events = list(blocking_events(user))
    form = DeleteAccountForm(request.POST or None, user=user)
    if request.method == "POST" and not events and form.is_valid():
        anonymize_user(user)
        logout(request)
        messages.success(request, "Votre compte a été supprimé.")
        return redirect("home")
    return render(request, "accounts/delete.html", {"form": form, "events": events})


def inactive_users(now=None):
    """Comptes sans connexion depuis ACCOUNT_INACTIVE_MONTHS mois et sans
    lien avec un événement en cours. Vide si le réglage vaut 0."""
    from events.models import Event

    months = settings.ACCOUNT_INACTIVE_MONTHS
    if not months:
        return User.objects.none()
    limit = (now or timezone.now()) - timedelta(days=30 * months)
    current = ~Q(status=Event.Status.ARCHIVED)
    active_event_ids = Event.objects.filter(current).values("id")
    return (
        User.objects.filter(is_active=True, is_staff=False)
        .filter(Q(last_login__lt=limit) | Q(last_login__isnull=True, date_joined__lt=limit))
        .exclude(owned_events__in=active_event_ids)
        .exclude(guest_entries__event__in=active_event_ids)
        .exclude(memberships__event__in=active_event_ids)
        .distinct()
    )
