"""Test de charge : beaucoup de clients en même temps, chacun pour son usage.

Simule en parallèle des invités qui ouvrent le lien commun, la page de leur
carton et la galerie, des visiteurs de la page d'accueil et des organisateurs
connectés qui consultent leur tableau de bord. Ne lancer QUE sur une copie de
test (jamais sur le site des clients) : il crée du trafic réel.

Préparation, sur le serveur de test :
    python manage.py seed_demo            # données de démonstration
    python manage.py loadtest_session <slug>   # cookie de l'organisateur

Lancement (depuis un autre ordinateur que le serveur) :
    pip install -r requirements-dev.txt
    set MM_SHARE_TOKEN=...      jeton du lien commun (/e/<jeton>/)
    set MM_GUEST_LINK=...       jeton d'un lien personnel (/i/<jeton>/)
    set MM_EVENT_SLUG=...       adresse de l'événement de démonstration
    set MM_SESSION=...          cookie affiché par loadtest_session
    locust -f loadtest/locustfile.py --host https://test.exemple.ci

Puis ouvrir http://localhost:8089, choisir le nombre d'utilisateurs
(ex. 300, 20 nouveaux par seconde) et regarder les temps de réponse
(colonne 95%ile) et les erreurs. Objectif : 95 % des pages sous 1 seconde,
aucune erreur.
"""

import os

from locust import HttpUser, between, task

SHARE = os.environ.get("MM_SHARE_TOKEN", "")
GUEST = os.environ.get("MM_GUEST_LINK", "")
SLUG = os.environ.get("MM_EVENT_SLUG", "")
SESSION = os.environ.get("MM_SESSION", "")


class Visitor(HttpUser):
    """Quelqu'un qui découvre le site et ouvre la page de connexion."""

    weight = 3
    wait_time = between(2, 6)

    @task(3)
    def home(self):
        self.client.get("/")

    @task(1)
    def login_page(self):
        self.client.get("/compte/connexion/")


class Guest(HttpUser):
    """Invité : lien commun, puis son carton, puis la galerie."""

    weight = 6
    wait_time = between(1, 4)

    @task(2)
    def shared_link(self):
        if SHARE:
            self.client.get(f"/e/{SHARE}/", name="/e/[jeton]/")

    @task(3)
    def invitation(self):
        if GUEST:
            self.client.get(f"/i/{GUEST}/", name="/i/[jeton]/")

    @task(1)
    def health(self):
        self.client.get("/sante/")


class Organizer(HttpUser):
    """Organisateur connecté : résumé, liste des invités, export."""

    weight = 2
    wait_time = between(2, 5)

    def on_start(self):
        if SESSION:
            self.client.cookies.set("sessionid", SESSION)

    @task(3)
    def overview(self):
        if SESSION and SLUG:
            self.client.get(f"/tableau/{SLUG}/", name="/tableau/[slug]/")

    @task(3)
    def guests(self):
        if SESSION and SLUG:
            self.client.get(f"/tableau/{SLUG}/invites/", name="/tableau/[slug]/invites/")

    @task(1)
    def dashboard(self):
        if SESSION:
            self.client.get("/tableau/", name="/tableau/")
