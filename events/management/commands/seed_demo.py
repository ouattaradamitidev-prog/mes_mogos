"""Crée un événement de démonstration (local uniquement).

    python manage.py seed_demo

Organisateur : 07 00 00 00 01 (connexion par code SMS affiché dans la console).
"""

from datetime import date, time, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from events.models import CardTemplate, Event, Guest, GuestCeremony, Plan
from events.services import create_event


class Command(BaseCommand):
    help = "Crée des données de démonstration."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Réservé au développement (DEBUG=True).")
        owner, _ = User.objects.get_or_create_by_phone("0700000001", "Awa Koné")
        if Event.objects.filter(slug="mariage-awa-et-yao").exists():
            self.stdout.write("Démo déjà présente : /mariage-awa-et-yao/")
            return
        event = create_event(
            owner,
            {"event_type": "mariage", "title": "Mariage Awa et Yao", "invite_mode": "ouvert",
             "message": "Nous serions heureux de vous compter parmi nous pour célébrer notre union.",
             "menu_options": "Poulet braisé, Poisson braisé, Végétarien"},
            plan=Plan.objects.get(code="premium"),
        )
        event.slug = "mariage-awa-et-yao"
        event.status = Event.Status.PUBLISHED
        event.card_template = CardTemplate.objects.filter(event_type="mariage", style="pagne").first()
        event.primary_color = "#B4451F"
        event.save()
        start = date.today() + timedelta(days=30)
        places = {
            "Dot": (start - timedelta(days=7), time(15, 0), "Domicile familial, Bingerville"),
            "Mariage civil": (start, time(10, 0), "Mairie de Cocody"),
            "Mariage religieux": (start, time(14, 0), "Cathédrale Saint-Paul du Plateau"),
            "Réception": (start, time(19, 30), "Espace Latrille Events, Cocody"),
        }
        for c in event.ceremonies.all():
            c.date, c.time, c.venue = places[c.name]
            c.save()
        reception = event.ceremonies.get(name="Réception")
        for i, (name, comp) in enumerate([("Koffi Yao", 1), ("Adjoua Kouassi", 0), ("Mariam Traoré", 2)], start=10):
            g = Guest.objects.create(event=event, name=name, phone=f"+22505000000{i}", companions=comp, status="confirme")
            GuestCeremony.objects.create(guest=g, ceremony=reception)
        Guest.objects.create(event=event, name="Tantie Brigitte", phone="+2250500000020", added_by_organizer=True)
        self.stdout.write(self.style.SUCCESS("Démo créée : /mariage-awa-et-yao/ — organisateur 07 00 00 00 01"))
