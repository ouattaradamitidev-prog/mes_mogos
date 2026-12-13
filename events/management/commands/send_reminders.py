"""Rappel SMS la veille de chaque cérémonie, pour les formules qui l'incluent.

À lancer une fois par jour (cron, ou Celery beat en production) :
    python manage.py send_reminders
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.sms import send_sms
from events.models import Ceremony, Event, GuestCeremony, Guest


class Command(BaseCommand):
    help = "Envoie le rappel de la veille aux invités confirmés."

    def handle(self, *args, **options):
        tomorrow = timezone.localdate() + timedelta(days=1)
        ceremonies = Ceremony.objects.filter(
            date=tomorrow, event__status=Event.Status.PUBLISHED, event__plan__sms_reminders=True
        ).select_related("event")
        sent = 0
        for ceremony in ceremonies:
            links = GuestCeremony.objects.filter(ceremony=ceremony, guest__status=Guest.Status.CONFIRMED).select_related("guest")
            when = f" à {ceremony.time.strftime('%Hh%M')}" if ceremony.time else ""
            where = f", {ceremony.venue}" if ceremony.venue else ""
            for link in links.filter(reminded_at__isnull=True):
                # Réservé avant l'envoi : une commande lancée deux fois (cron
                # en double, relance après erreur) n'envoie pas deux rappels.
                if not GuestCeremony.objects.filter(pk=link.pk, reminded_at__isnull=True).update(reminded_at=timezone.now()):
                    continue
                send_sms(
                    link.guest.phone,
                    f"Rappel : {ceremony.event.title} - {ceremony.name} demain{when}{where}. "
                    "Pensez à votre carton avec QR code.",
                )
                sent += 1
        self.stdout.write(self.style.SUCCESS(f"{sent} rappel(s) envoyé(s)."))
