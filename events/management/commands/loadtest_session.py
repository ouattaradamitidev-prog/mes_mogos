"""Ouvre une session pour l'organisateur d'un événement et affiche son
cookie, pour le test de charge (loadtest/locustfile.py).

Réservé à un serveur de TEST : refusé si le débogage est coupé, sauf avec
--serveur-de-test. La session se ferme avec : manage.py clearsessions, ou en
supprimant le compte de démonstration.
"""

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError

from events.models import Event


class Command(BaseCommand):
    help = "Affiche un cookie de session d'organisateur pour le test de charge."

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("--serveur-de-test", action="store_true", dest="test_server")

    def handle(self, slug, test_server=False, **options):
        if not settings.DEBUG and not test_server:
            raise CommandError("Réservé à un serveur de test : relancez avec --serveur-de-test si c'est le cas.")
        event = Event.objects.select_related("owner").filter(slug=slug).first()
        if event is None:
            raise CommandError(f"Aucun événement « {slug} ».")
        user = event.owner
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session.create()
        self.stdout.write(f"MM_SESSION={session.session_key}")
        self.stdout.write(f"MM_EVENT_SLUG={event.slug}")
        self.stdout.write(f"MM_SHARE_TOKEN={event.share_token}")
        guest = event.guests.exclude(link_token="").first()
        if guest:
            self.stdout.write(f"MM_GUEST_LINK={guest.link_token}")
