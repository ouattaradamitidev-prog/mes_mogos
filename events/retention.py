"""Fin de conservation des événements (déclaration ARTCI, page Conditions).

- Galerie publiée avec une formule qui la conserve : fin de conservation de
  la formule, comptée depuis la première publication (gallery_expires_at).
- Sinon (formules sans galerie, galerie jamais publiée) :
  EVENT_RETENTION_MONTHS mois après la dernière cérémonie datée, ou
  UNDATED_EVENT_RETENTION_MONTHS mois après la création si aucune
  cérémonie n'a de date.
"""

from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import CharField, Value
from django.db.models.functions import Cast, Concat
from django.utils import timezone


def event_expires_at(event, last_ceremony_date: date | None) -> datetime:
    from gallery.views import add_months, gallery_expires_at

    gallery_end = gallery_expires_at(event)
    if gallery_end is not None:
        return gallery_end
    if last_ceremony_date is not None:
        # Le lendemain de la dernière cérémonie, à minuit (heure locale).
        start = timezone.make_aware(datetime.combine(last_ceremony_date + timedelta(days=1), time.min))
        return add_months(start, settings.EVENT_RETENTION_MONTHS)
    return add_months(event.created_at, settings.UNDATED_EVENT_RETENTION_MONTHS)


@transaction.atomic
def archive_event(event):
    """Fin de vie d'un événement (purge, ou suppression d'un événement payé
    dont on garde les paiements) : médias, couverture et image du carton
    supprimés, invités anonymisés, événement archivé et en lecture seule."""
    from gallery.models import Media

    from .files import delete_files_on_commit
    from .models import Event

    files = [event.cover, event.custom_card]
    Media.objects.filter(album__event=event).delete()  # fichiers effacés par gallery/signals.py
    # Numéro remplacé par une valeur unique (contrainte événement + téléphone).
    event.guests.update(phone=Concat(Value("anon-"), Cast("id", CharField())), name="Invité", user=None)
    event.status = Event.Status.ARCHIVED
    event.gallery_published_at = None
    event.cover = event.custom_card = None
    event.save(update_fields=["status", "gallery_published_at", "cover", "custom_card"])
    delete_files_on_commit(*files)  # après validation : rien de perdu si ça échoue
