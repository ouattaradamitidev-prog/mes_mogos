"""SMS « les photos sont en ligne » aux invités, pour les formules avec SMS.

À lancer toutes les 10 minutes (cron) : la publication de la galerie ne fait
que la marquer, les SMS partent ici, sans faire attendre l'organisateur.
    python manage.py send_gallery_sms
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import Event
from events.services import notify_gallery_published

# Les invités qui confirment longtemps après la publication ne reçoivent pas
# ce SMS : il annonce une publication récente.
WINDOW_DAYS = 7


class Command(BaseCommand):
    help = "Prévient par SMS les invités confirmés que les photos sont en ligne."

    def handle(self, *args, **options):
        events = Event.objects.filter(
            status=Event.Status.PUBLISHED,
            plan__sms_reminders=True,
            gallery_published_at__isnull=False,
            gallery_first_published_at__gte=timezone.now() - timedelta(days=WINDOW_DAYS),
        ).select_related("plan")
        sent = failed = 0
        for event in events:
            s, f = notify_gallery_published(event)
            sent += s
            failed += f
        self.stdout.write(self.style.SUCCESS(f"{sent} SMS photos envoyé(s)."))
        if failed:
            self.stderr.write(f"{failed} SMS photos en échec, réessayés à la prochaine exécution.")
