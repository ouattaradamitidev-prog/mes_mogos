import json
from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.models import EventMember, Guest, GuestCeremony

from .helpers import make_event, make_user


FUTURE = date.today() + timedelta(days=30)


class IsolationTests(TestCase):
    """Règle de sécurité n° 1 : un organisateur ne voit jamais un autre événement."""

    def setUp(self):
        self.alice = make_user("0700000001", "Alice")
        self.bob = make_user("0700000002", "Bob")
        self.event = make_event(self.alice)
        Guest.objects.create(event=self.event, name="Invité secret", phone="+2250700000099")

    def test_other_organizer_gets_404_everywhere(self):
        self.client.force_login(self.bob)
        slug = self.event.slug
        for name in ["overview", "settings", "guests", "guests_export", "ceremonies", "members", "plans", "scan", "scan_data"]:
            resp = self.client.get(reverse(f"events:{name}", args=[slug]))
            self.assertEqual(resp.status_code, 404, name)
        for name in ["manage", "upload", "zip"]:
            self.assertEqual(self.client.get(reverse(f"gallery:{name}", args=[slug])).status_code, 404, name)

    def test_dashboard_lists_only_own_events(self):
        make_event(self.bob, title="Anniversaire de Bob")
        self.client.force_login(self.bob)
        resp = self.client.get(reverse("events:dashboard"))
        self.assertContains(resp, "Anniversaire de Bob")
        self.assertNotContains(resp, "Awa et Yao")

    def test_account_without_event_sees_empty_dashboard_and_no_event_page(self):
        """Les invités n'ont pas de compte : un compte sans événement voit un
        tableau de bord vide, et l'adresse d'un événement ne montre rien."""
        koffi = make_user("0500000020", "Koffi")
        self.client.force_login(koffi)
        resp = self.client.get(reverse("events:dashboard"))
        self.assertContains(resp, "aucun événement")
        self.assertNotContains(resp, "Awa et Yao")
        self.assertEqual(self.client.get(reverse("events:public", args=[self.event.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse("events:cover", args=[self.event.slug])).status_code, 404)

    def test_organizer_menu_points_to_dashboard(self):
        self.client.force_login(self.alice)
        resp = self.client.get(reverse("events:dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'href="{reverse("events:dashboard")}"')

    def test_photographer_cannot_see_guest_list(self):
        EventMember.objects.create(event=self.event, user=self.bob, role="photographe")
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse("events:guests", args=[self.event.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse("gallery:upload", args=[self.event.slug])).status_code, 200)

    def test_coorganizer_cannot_pay_or_delete(self):
        EventMember.objects.create(event=self.event, user=self.bob, role="coorganisateur")
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse("events:guests", args=[self.event.slug])).status_code, 200)
        resp = self.client.post(reverse("events:pay", args=[self.event.slug, "premium"]))
        self.assertEqual(resp.status_code, 404)
        resp = self.client.post(reverse("events:delete", args=[self.event.slug]), {"confirm": self.event.slug})
        self.assertEqual(resp.status_code, 404)


PROFILE = {"organizer_name": "Awa Koné", "organizer_email": "awa@example.com", "accept_terms": "on"}


class EventCreationTests(TestCase):
    def test_default_ceremonies_by_type(self):
        user = make_user("0700000001")
        self.client.force_login(user)
        self.client.post(
            reverse("events:create"),
            {"event_type": "funerailles", "title": "Obsèques de Papa",
             "primary_color": "#333333", "secondary_color": "#eeeeee",
             "date": FUTURE.isoformat(), "time": "09:00", "venue": "Domicile familial, Yopougon", **PROFILE},
        )
        event = user.owned_events.get()
        # Formule gratuite : 1 cérémonie, galerie désactivée par défaut pour des funérailles.
        self.assertEqual(list(event.ceremonies.values_list("name", flat=True)), ["Veillée"])
        self.assertFalse(event.gallery_enabled)
        self.assertEqual(event.slug, "obseques-de-papa")
        # Date, heure et lieu remplissent la première cérémonie.
        veillee = event.ceremonies.get()
        self.assertEqual((veillee.date, veillee.time.strftime("%H:%M"), veillee.venue), (FUTURE, "09:00", "Domicile familial, Yopougon"))

    def test_date_time_and_venue_are_required(self):
        user = make_user("0700000001")
        self.client.force_login(user)
        base = {"event_type": "mariage", "title": "Mariage de Awa",
                "primary_color": "#333333", "secondary_color": "#eeeeee",
                "date": FUTURE.isoformat(), "time": "10:00", "venue": "Mairie de Cocody", **PROFILE}
        for field in ["date", "time", "venue", "title", "event_type", "organizer_name", "organizer_email", "accept_terms"]:
            data = {**base, field: ""}
            resp = self.client.post(reverse("events:create"), data)
            self.assertEqual(resp.status_code, 200, field)
            self.assertTrue(resp.context["form"].errors.get(field), field)
        resp = self.client.post(reverse("events:create"), {**base, "date": "2020-01-01"})
        self.assertContains(resp, "La date ne peut pas être passée.")
        resp = self.client.post(reverse("events:create"), {**base, "organizer_name": "Awa"})
        self.assertContains(resp, "Indiquez votre prénom et votre nom.")
        self.assertFalse(user.owned_events.exists())
        user.refresh_from_db()
        self.assertIsNone(user.terms_accepted_at)

    def test_organizer_profile_asked_once(self):
        user = make_user("0700000001")
        self.client.force_login(user)
        url = reverse("events:create")
        self.assertContains(self.client.get(url), "Vous, l'organisateur")
        event = {"event_type": "anniversaire", "title": "Les 40 ans de Yao",
                 "primary_color": "#333333", "secondary_color": "#eeeeee",
                 "date": FUTURE.isoformat(), "time": "20:00", "venue": "Maquis Le Baobab"}
        self.client.post(url, {**event, **PROFILE, "company": "Awa Events"})
        user.refresh_from_db()
        self.assertEqual((user.name, user.email, user.company), ("Awa Koné", "awa@example.com", "Awa Events"))
        self.assertIsNotNone(user.terms_accepted_at)
        # Deuxième événement : le profil n'est plus demandé.
        resp = self.client.get(url)
        self.assertNotContains(resp, "Vous, l'organisateur")
        self.client.post(url, {**event, "title": "Baptême de Léa"})
        self.assertEqual(user.owned_events.count(), 2)


class ScanTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001")
        self.event = make_event(self.owner)
        self.reception = self.event.ceremonies.get(name="Réception")
        self.dot = self.event.ceremonies.get(name="Dot")
        self.guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000010", status="confirme", companions=2)
        GuestCeremony.objects.create(guest=self.guest, ceremony=self.reception)
        self.controller = make_user("0700000003")
        EventMember.objects.create(event=self.event, user=self.controller, role="controleur")
        self.client.force_login(self.controller)
        self.url = reverse("events:scan_check", args=[self.event.slug])

    def scan(self, payload, ceremony):
        return self.client.post(self.url, json.dumps({"payload": payload, "ceremony": ceremony.pk}), content_type="application/json").json()

    def test_scan_sequence(self):
        r = self.scan(self.guest.qr_payload, self.reception)
        self.assertEqual((r["color"], r["name"], r["seats"]), ("green", "Koffi", 3))
        r = self.scan(self.guest.qr_payload, self.reception)
        self.assertEqual((r["result"], r["color"]), ("already", "orange"))
        r = self.scan(self.guest.qr_payload, self.dot)
        self.assertEqual((r["result"], r["ceremonies"]), ("wrong_ceremony", ["Réception"]))

    def test_forged_or_unknown_codes_are_red(self):
        self.assertEqual(self.scan(self.guest.qr_token, self.reception)["color"], "red")  # non signé
        self.assertEqual(self.scan(self.guest.qr_token + ":faux", self.reception)["color"], "red")
        self.assertEqual(self.scan("n'importe quoi", self.reception)["color"], "red")

    def test_simultaneous_scans_only_one_welcome(self):
        """Deux contrôleurs lisent le même carton au même instant : le
        second, qui a vu l'invité « pas encore arrivé », reçoit « déjà scanné »."""
        from unittest import mock

        from events import views_scan

        real = views_scan.scan_result
        stale = real(self.guest, self.reception)  # lu avant l'arrivée enregistrée par l'autre
        GuestCeremony.objects.filter(guest=self.guest, ceremony=self.reception).update(arrived_at=timezone.now())
        with mock.patch.object(views_scan, "scan_result", side_effect=[stale, real(self.guest, self.reception)]):
            r = self.scan(self.guest.qr_payload, self.reception)
        self.assertEqual((r["result"], r["color"]), ("already", "orange"))

    def test_logged_out_pages_wipe_scan_data(self):
        self.client.logout()
        self.assertContains(self.client.get(reverse("legal")), "js/forget-scan.js")
        self.client.force_login(self.controller)
        self.assertNotContains(self.client.get(reverse("legal")), "js/forget-scan.js")

    def test_qr_payload_contains_no_personal_data(self):
        self.assertNotIn("Koffi", self.guest.qr_payload)
        self.assertNotIn("0500000010", self.guest.qr_payload)

    def test_offline_list_and_sync(self):
        data = self.client.get(reverse("events:scan_data", args=[self.event.slug])).json()
        self.assertIn(self.guest.qr_token, data["guests"])
        self.assertNotIn("phone", json.dumps(data))
        type(self.event).objects.filter(pk=self.event.pk).update(created_at=timezone.now() - timedelta(days=30))
        scanned = (timezone.now() - timedelta(minutes=10)).replace(microsecond=0)
        resp = self.sync(scanned.isoformat())
        self.assertEqual(resp.json()["synced"], 1)
        link = GuestCeremony.objects.get(guest=self.guest, ceremony=self.reception)
        self.assertEqual(link.arrived_at, scanned)  # heure du téléphone conservée

    def sync(self, scanned_at):
        return self.client.post(
            reverse("events:scan_sync", args=[self.event.slug]),
            json.dumps({"scans": [{"payload": self.guest.qr_payload, "ceremony": self.reception.pk, "scanned_at": scanned_at}]}),
            content_type="application/json",
        )

    def test_card_used_twice_offline_is_reported(self):
        """Deux contrôleurs hors ligne laissent entrer le même carton :
        le second est signalé à la synchronisation."""
        type(self.event).objects.filter(pk=self.event.pk).update(created_at=timezone.now() - timedelta(days=30))
        first = (timezone.now() - timedelta(minutes=20)).replace(microsecond=0)
        second = (timezone.now() - timedelta(minutes=10)).replace(microsecond=0)
        self.assertEqual(self.sync(first.isoformat()).json()["conflicts"], [])
        other = make_user("0700000004")
        EventMember.objects.create(event=self.event, user=other, role="controleur")
        self.client.force_login(other)
        with self.assertLogs("mesmogos", "WARNING"):
            conflicts = self.sync(second.isoformat()).json()["conflicts"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["name"], self.guest.name)
        self.assertEqual(conflicts[0]["first_scan"], first.isoformat())
        link = GuestCeremony.objects.get(guest=self.guest, ceremony=self.reception)
        self.assertEqual(link.arrived_at, first)  # premier passage conservé

    def test_resent_sync_is_not_a_conflict(self):
        """Réponse perdue : le téléphone renvoie les mêmes scans."""
        type(self.event).objects.filter(pk=self.event.pk).update(created_at=timezone.now() - timedelta(days=30))
        scanned = (timezone.now() - timedelta(minutes=10)).replace(microsecond=0).isoformat()
        self.sync(scanned)
        self.assertEqual(self.sync(scanned).json()["conflicts"], [])

    def test_implausible_offline_time_is_replaced(self):
        """Téléphone mal réglé : 2019, 2030, ou une valeur illisible."""
        for bad in ["2019-01-01T10:00:00+00:00", "2030-01-01T10:00:00+00:00", "2026-12-13T10:00:00", "n'importe quoi"]:
            with self.subTest(bad):
                GuestCeremony.objects.filter(guest=self.guest).update(arrived_at=None)
                before = timezone.now()
                self.sync(bad)
                link = GuestCeremony.objects.get(guest=self.guest, ceremony=self.reception)
                self.assertGreaterEqual(link.arrived_at, before)  # heure de réception

    def test_excel_export(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("events:guests_export", args=[self.event.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b"PK"))


class ScanByNameTests(ScanTests):
    """Invité retrouvé par son nom : téléphone déchargé, carton oublié,
    QR code illisible ou périmé."""

    def post(self, body):
        return self.client.post(self.url, json.dumps(body), content_type="application/json").json()

    def test_arrival_by_name_counts_like_a_scan(self):
        r = self.post({"token": self.guest.qr_token, "ceremony": self.reception.pk})
        self.assertEqual((r["color"], r["name"]), ("green", "Koffi"))
        link = GuestCeremony.objects.get(guest=self.guest, ceremony=self.reception)
        self.assertEqual(link.scanned_by, self.controller)
        # Puis son QR code : déjà entré.
        r = self.scan(self.guest.qr_payload, self.reception)
        self.assertEqual(r["result"], "already")

    def test_offline_arrival_by_name_is_synced(self):
        sync = reverse("events:scan_sync", args=[self.event.slug])
        body = {"scans": [{"token": self.guest.qr_token, "ceremony": self.reception.pk, "scanned_at": timezone.now().isoformat()}, "junk"]}
        r = self.client.post(sync, json.dumps(body), content_type="application/json").json()
        self.assertEqual(r["synced"], 1)
        self.assertTrue(GuestCeremony.objects.get(guest=self.guest, ceremony=self.reception).arrived_at)

    def test_unknown_token_and_unconfirmed_guest(self):
        self.assertEqual(self.post({"token": "inconnu", "ceremony": self.reception.pk})["result"], "unknown")
        self.guest.status = "attente"
        self.guest.save()
        self.assertEqual(self.post({"token": self.guest.qr_token, "ceremony": self.reception.pk})["result"], "unknown")

    def test_scan_page_has_name_search(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("events:scan", args=[self.event.slug])), 'id="search"')


class ScanOfflineTests(TestCase):
    """Page de scan utilisable sans réseau : bibliothèques hébergées sur le
    site et service worker."""

    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="premium")
        self.client.force_login(self.owner)

    def test_no_cdn_left_on_app_pages(self):
        page = self.client.get(reverse("events:scan", args=[self.event.slug]))
        self.assertNotContains(page, "unpkg.com")
        self.assertNotContains(page, "jsdelivr")
        self.assertContains(page, "/static/vendor/htmx-2.0.4.min.js")
        self.assertContains(page, 'data-jsqr-url="/static/vendor/jsqr-1.4.0.js"')
        self.assertContains(page, f'data-sw-url="/tableau/{self.event.slug}/scan/sw.js"')

    def test_service_worker(self):
        resp = self.client.get(reverse("events:scan_sw", args=[self.event.slug]))
        self.assertEqual(resp["Content-Type"], "application/javascript; charset=utf-8")
        self.assertEqual(resp["Cache-Control"], "no-cache")
        body = resp.content.decode()
        self.assertIn(f'const PAGE = "/tableau/{self.event.slug}/scan/";', body)
        for asset in ["/static/js/scan.js", "/static/vendor/jsqr-1.4.0.js", "/static/css/app.css"]:
            self.assertIn(f'"{asset}"', body)
        self.assertRegex(body, r'const CACHE = "mesmogos-scan-%s-[0-9a-f]{12}";' % self.event.slug)

    def test_service_worker_follows_scan_permissions(self):
        stranger = make_user("0700000002", "Yao Kouassi")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse("events:scan_sw", args=[self.event.slug])).status_code, 404)

    def test_vendored_files_match_their_recorded_hash(self):
        import hashlib
        import re
        from pathlib import Path

        from django.conf import settings

        vendor = Path(settings.BASE_DIR) / "static" / "vendor"
        table = (vendor / "SOURCES.md").read_text(encoding="utf-8")
        for name, digest in re.findall(r"\| `([^`]+\.js)` \|.*\| `([0-9a-f]{64})` \|", table):
            self.assertEqual(hashlib.sha256((vendor / name).read_bytes()).hexdigest(), digest, name)


class DefaultScanCeremonyTests(TestCase):
    """Cérémonie choisie d'office à l'ouverture du scan."""

    def setUp(self):
        from datetime import time as clock

        self.owner = make_user("0700000001")
        self.event = make_event(self.owner)
        self.event.ceremonies.all().delete()
        self.dot = self.event.ceremonies.create(name="Dot", date=date(2027, 1, 3), time=clock(15), order=0)
        self.civil = self.event.ceremonies.create(name="Mariage civil", date=date(2027, 1, 10), time=clock(10), order=1)
        self.reception = self.event.ceremonies.create(name="Réception", date=date(2027, 1, 10), time=clock(19, 30), order=2)
        self.ceremonies = list(self.event.ceremonies.all())

    def pick(self, when):
        from datetime import datetime

        from events.views_scan import default_ceremony

        return default_ceremony(self.ceremonies, timezone.make_aware(datetime.fromisoformat(when)))

    def test_next_ceremony_before_the_first_day(self):
        self.assertEqual(self.pick("2026-12-15 12:00"), self.dot)

    def test_upcoming_ceremony_between_two_days(self):
        self.assertEqual(self.pick("2027-01-05 12:00"), self.civil)

    def test_on_the_day_the_last_started_ceremony(self):
        self.assertEqual(self.pick("2027-01-10 08:00"), self.civil)
        self.assertEqual(self.pick("2027-01-10 15:00"), self.civil)
        self.assertEqual(self.pick("2027-01-10 20:00"), self.reception)

    def test_after_the_event_the_first_one(self):
        self.assertEqual(self.pick("2027-02-01 12:00"), self.dot)

    def test_scan_page_preselects_it(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("events:scan", args=[self.event.slug]))
        self.assertContains(resp, f'<option value="{self.dot.pk}" selected>')


class MobileTableLabelTests(TestCase):
    """Sur téléphone, les en-têtes sont masqués : chaque valeur garde son intitulé."""

    def test_overview_and_guest_list_label_their_values(self):
        owner = make_user("0700000001")
        event = make_event(owner)
        Guest.objects.create(event=event, name="Koffi Yao", phone="+2250500000010", status="confirme")
        self.client.force_login(owner)
        resp = self.client.get(reverse("events:overview", args=[event.slug]))
        self.assertContains(resp, 'data-label="Invités"')
        resp = self.client.get(reverse("events:guests", args=[event.slug]))
        self.assertContains(resp, 'data-label="Places"')
