"""Isolation des événements : règle de sécurité n° 1.

Toute vue qui touche un événement passe par get_event_for_role(). Elle renvoie
404 si l'utilisateur n'a pas le rôle demandé sur CET événement, de sorte qu'un
organisateur ne voie jamais les invités ou les photos d'un autre événement.
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404

from .models import Event, EventMember, Guest

OWNER = "proprietaire"
COORG = EventMember.Role.COORGANIZER
PHOTOGRAPHER = EventMember.Role.PHOTOGRAPHER
CONTROLLER = EventMember.Role.CONTROLLER

# Qui peut faire quoi.
MANAGE = {OWNER, COORG}  # invités, cérémonies, carton, galerie, membres
PAY = {OWNER}  # paiement et suppression
UPLOAD = {OWNER, COORG, PHOTOGRAPHER}
SCAN = {OWNER, COORG, CONTROLLER}


def roles_for(user, event):
    if not user.is_authenticated:
        return set()
    roles = set(EventMember.objects.filter(event=event, user=user).values_list("role", flat=True))
    if event.owner_id == user.id:
        roles.add(OWNER)
    return roles


def roles_by_event(user, events):
    """Rôles de l'utilisateur pour plusieurs événements, en une requête
    (même résultat que roles_for appelé sur chacun)."""
    events = list(events)
    roles = {e.pk: set() for e in events}
    if not user.is_authenticated:
        return roles
    links = EventMember.objects.filter(user=user, event__in=[e.pk for e in events]).values_list("event_id", "role")
    for event_id, role in links:
        roles[event_id].add(role)
    for e in events:
        if e.owner_id == user.id:
            roles[e.pk].add(OWNER)
    return roles


class EventArchived(PermissionDenied):
    """Événement archivé : consultable, plus modifiable (refus 403)."""


def get_event_for_role(request, slug, allowed):
    """L'événement si l'utilisateur a l'un des rôles demandés (sinon 404).
    Un événement archivé est en lecture seule : toute requête qui modifie
    (POST…) est refusée, même pour l'administration, car ses photos et ses
    invités ont été effacés ou anonymisés et rien ne serait plus purgé."""
    user = request.user
    event = get_object_or_404(Event.objects.select_related("plan", "owner"), slug=slug)
    if not (user.is_authenticated and user.is_superuser) and not roles_for(user, event) & set(allowed):
        raise Http404
    if event.status == Event.Status.ARCHIVED and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise EventArchived("Cet événement est archivé : il ne peut plus être modifié.")
    return event


def guest_for(user, event):
    """L'inscription de cet utilisateur à cet événement, ou None."""
    if not user.is_authenticated:
        return None
    return Guest.objects.filter(event=event, user=user).first()


def events_for(user):
    """Événements que l'utilisateur gère, photographie ou contrôle."""
    member_ids = EventMember.objects.filter(user=user).values_list("event_id", flat=True)
    from django.db.models import Q

    return Event.objects.filter(Q(owner=user) | Q(id__in=member_ids)).distinct()
