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
