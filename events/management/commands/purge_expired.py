"""Fin de conservation (events/retention.py) : archive les événements
expirés (médias, couverture et image du carton supprimés, invités
anonymisés), efface les vieux codes à usage unique (avec leur
adresse IP) et anonymise les comptes inactifs, conformément à la
déclaration ARTCI.

À lancer une fois par jour :
    python manage.py purge_expired [--dry-run]
"""

from datetime import timedelta

from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import CharField, Max, Value
from django.db.models.functions import Cast, Concat
from django.utils import timezone

from accounts.deletion import anonymize_user, inactive_users
from accounts.models import LoginFailure, PhoneCode
from events.models import Event
from gallery.models import Media
from events.files import delete_files_on_commit
from events.retention import event_expires_at


CODES_RETENTION_DAYS = 7


class Command(BaseCommand):
    help = "Supprime les médias et anonymise les invités des événements expirés."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    @staticmethod
    @transaction.atomic
    def archive(event):
        """Supprime les médias, la couverture et l'image du carton (des
        photos de personnes), anonymise les invités et archive."""
        files = [event.cover, event.custom_card]
        Media.objects.filter(album__event=event).delete()  # fichiers effacés par gallery/signals.py
        # Numéro remplacé par une valeur unique (contrainte événement + téléphone).
        event.guests.update(phone=Concat(Value("anon-"), Cast("id", CharField())), name="Invité", user=None)
        event.status = Event.Status.ARCHIVED
        event.cover = event.custom_card = None
        event.save(update_fields=["status", "cover", "custom_card"])
        delete_files_on_commit(*files)  # après validation : rien de perdu si ça échoue

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        count = 0
        # Les événements déjà archivés ont été traités : on ne les reprend pas.
        events = (
            Event.objects.exclude(status=Event.Status.ARCHIVED)
            .select_related("plan")
            .annotate(last_ceremony_date=Max("ceremonies__date"))
        )
        for event in events:
            expires = event_expires_at(event, event.last_ceremony_date)
            if expires > now:
                continue
            count += 1
            self.stdout.write(f"Expiré : {event.slug} (fin le {expires:%d/%m/%Y})")
            if not dry_run:
                self.archive(event)
        self.stdout.write(self.style.SUCCESS(f"{count} événement(s) expiré(s)."))

        # Codes à usage unique de plus de CODES_RETENTION_DAYS jours : ils ne
        # servent plus aux limites d'envoi (24 h) et contiennent l'adresse IP
        # du demandeur, une donnée personnelle à ne pas garder.
        old_codes = PhoneCode.objects.filter(created_at__lt=now - timedelta(days=CODES_RETENTION_DAYS))
        n = old_codes.count()
        if not dry_run:
            old_codes.delete()
        self.stdout.write(f"{n} code(s) de plus de {CODES_RETENTION_DAYS} jours supprimé(s).")
        old_failures = LoginFailure.objects.filter(created_at__lt=now - timedelta(days=CODES_RETENTION_DAYS))
        if not dry_run:
            old_failures.delete()

        # Sessions de connexion expirées : Django ne les efface jamais seul
        # (une ligne par session, avec l'identifiant de l'utilisateur).
        expired = Session.objects.filter(expire_date__lt=now)
        n = expired.count()
        if not dry_run:
            expired.delete()
        self.stdout.write(f"{n} session(s) expirée(s) supprimée(s).")

        # Comptes inactifs (ACCOUNT_INACTIVE_MONTHS, désactivé si 0).
        users = list(inactive_users(now))
        if not dry_run:
            for user in users:
                anonymize_user(user)
        self.stdout.write(f"{len(users)} compte(s) inactif(s) anonymisé(s).")
