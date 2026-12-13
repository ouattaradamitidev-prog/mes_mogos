"""Fin de conservation : supprime les médias des galeries expirées,
anonymise les invités, efface les vieux codes à usage unique (avec leur
adresse IP) et anonymise les comptes inactifs, conformément à la
déclaration ARTCI.

À lancer une fois par jour :
    python manage.py purge_expired [--dry-run]
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import CharField, Value
from django.db.models.functions import Cast, Concat
from django.utils import timezone

from accounts.deletion import anonymize_user, inactive_users
from accounts.models import LoginFailure, PhoneCode
from events.models import Event
from gallery.models import Media
from gallery.views import gallery_expires_at


CODES_RETENTION_DAYS = 7


class Command(BaseCommand):
    help = "Supprime les médias et anonymise les invités des événements expirés."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        count = 0
        for event in Event.objects.filter(gallery_first_published_at__isnull=False).select_related("plan"):
            expires = gallery_expires_at(event)
            if not expires or expires > now:
                continue
            count += 1
            self.stdout.write(f"Expiré : {event.slug} (fin le {expires:%d/%m/%Y})")
            if dry_run:
                continue
            for media in Media.objects.filter(album__event=event):
                for f in (media.original, media.web, media.thumb):
                    if f:
                        f.delete(save=False)
                media.delete()
            # Numéro remplacé par une valeur unique (contrainte événement + téléphone).
            event.guests.update(phone=Concat(Value("anon-"), Cast("id", CharField())), name="Invité", user=None)
            event.status = Event.Status.ARCHIVED
            event.save(update_fields=["status"])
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

        # Comptes inactifs (ACCOUNT_INACTIVE_MONTHS, désactivé si 0).
        users = list(inactive_users(now))
        if not dry_run:
            for user in users:
                anonymize_user(user)
        self.stdout.write(f"{len(users)} compte(s) inactif(s) anonymisé(s).")
