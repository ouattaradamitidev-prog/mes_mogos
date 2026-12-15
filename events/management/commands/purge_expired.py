"""Fin de conservation (events/retention.py) : archive les événements
expirés (médias, couverture et image du carton supprimés, invités
anonymisés), efface les vieux codes à usage unique (avec leur
adresse IP) et anonymise les comptes inactifs, conformément à la
déclaration ARTCI.

À lancer une fois par jour :
    python manage.py purge_expired [--dry-run]
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from accounts.deletion import anonymize_user, inactive_users
from accounts.models import LoginFailure, PhoneCode
from events.cards import purge_card_cache
from events.models import Event, JoinFailure
from gallery.models import Media
from gallery.tasks import build_media_variants
from events.retention import archive_event, event_expires_at


CODES_RETENTION_DAYS = 7


class Command(BaseCommand):
    help = "Supprime les médias et anonymise les invités des événements expirés."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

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
                archive_event(event)
        self.stdout.write(self.style.SUCCESS(f"{count} événement(s) expiré(s)."))

        # Photos restées en préparation (worker arrêté, redémarrage du
        # serveur pendant le traitement) : remises dans la file.
        stuck = list(Media.objects.filter(ready=False, created_at__lt=now - timedelta(hours=1)).values_list("pk", flat=True))
        if not dry_run:
            for pk in stuck:
                build_media_variants.enqueue(pk)
        self.stdout.write(f"{len(stuck)} photo(s) en préparation remise(s) dans la file.")

        # Tâches terminées de plus de 7 jours (file de tâches en base).
        if settings.TASKS["default"]["BACKEND"].startswith("django_tasks_db") and not dry_run:
            call_command("prune_db_task_results", min_age_days=7, failed_min_age_days=30, stdout=self.stdout)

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
        # Numéros refusés sur le lien commun : même durée, même raison.
        old_joins = JoinFailure.objects.filter(created_at__lt=now - timedelta(days=CODES_RETENTION_DAYS))
        if not dry_run:
            old_joins.delete()

        # Cartons gardés en cache sur le disque (nom et QR code) : effacés
        # une fois périmés, même si personne ne les redemande.
        if not dry_run:
            n = purge_card_cache()
            self.stdout.write(f"{n} carton(s) en cache périmé(s) effacé(s).")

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
