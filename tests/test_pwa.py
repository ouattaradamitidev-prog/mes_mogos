"""Application installable (PWA) : manifest, icônes, service worker du site,
page hors ligne."""

import json

from django.contrib.staticfiles import finders
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from events.models import Guest

from .helpers import make_event, make_user, open_link


class PwaTests(TestCase):
    def test_manifest_is_installable(self):
        with open(finders.find("site.webmanifest"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"].split("?")[0], "/tableau/")
        sizes = {(i["sizes"], i["purpose"]) for i in manifest["icons"]}
        self.assertIn(("192x192", "any"), sizes)
        self.assertIn(("512x512", "any"), sizes)
        self.assertIn(("512x512", "maskable"), sizes)
        for icon in manifest["icons"]:
            path = finders.find(icon["src"].removeprefix("/static/"))
            self.assertTrue(path, icon["src"])
            with Image.open(path) as img:
                self.assertEqual(f"{img.width}x{img.height}", icon["sizes"])

    def test_pages_link_the_manifest_and_icons(self):
        for url in [reverse("home"), reverse("accounts:login")]:
            html = self.client.get(url).content.decode()
            self.assertIn('rel="manifest" href="/static/site.webmanifest"', html)
            self.assertIn('rel="apple-touch-icon"', html)
        self.assertRedirects(self.client.get("/favicon.ico"), "/static/pwa/favicon-32.png", status_code=301, fetch_redirect_response=False)

    def test_service_worker_is_served_at_the_root(self):
        resp = self.client.get(reverse("app_sw"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(reverse("app_sw"), "/sw.js")
        self.assertTrue(resp["Content-Type"].startswith("application/javascript"))
        self.assertEqual(resp["Cache-Control"], "no-cache")
        body = resp.content.decode()
        self.assertIn('const OFFLINE = "/hors-ligne/";', body)
        self.assertIn("/static/css/app.css", body)
        self.assertRegex(body, r'const CACHE = "mesmogos-app-[0-9a-f]{12}";')

    def test_service_worker_registered_for_accounts_and_opened_invitations(self):
        self.assertNotIn("data-sw-url", self.client.get(reverse("accounts:login")).content.decode())
        owner = make_user("0700000001", "Awa Koné")
        self.client.force_login(owner)
        html = self.client.get(reverse("events:dashboard")).content.decode()
        self.assertIn('data-sw-url="/sw.js"', html)
        self.assertIn('id="install-app"', html)
        # Invité sans compte : sa page (et son carton) restent sur le téléphone.
        guest = Guest.objects.create(event=make_event(owner), name="Koffi Yao")
        phone = Client()
        self.assertNotIn("data-sw-url", phone.get(guest.get_absolute_url()).content.decode())  # pas encore ouvert
        open_link(phone, guest)
        self.assertIn('data-sw-url="/sw.js"', phone.get(guest.get_absolute_url()).content.decode())

    def test_service_worker_keeps_guest_pages(self):
        body = self.client.get(reverse("app_sw")).content.decode()
        self.assertIn(r"const CARD_PAGE = /^\/i\/[^/]+\/$/;", body)
        self.assertIn(r"const CARD_IMAGE = /^\/i\/[^/]+\/carton\.png$/;", body)

    def test_offline_page_has_nothing_personal(self):
        """Gardée sur le téléphone à l'installation : ni nom, ni jeton."""
        self.client.force_login(make_user("0700000001", "Awa Koné"))
        html = self.client.get(reverse("offline")).content.decode()
        self.assertIn("Vous êtes hors ligne", html)
        self.assertNotIn("Awa", html)
        self.assertNotIn("csrfmiddlewaretoken", html)
        self.assertNotIn("forget-scan.js", html)  # n'effacerait pas les cartons hors ligne

    def test_logged_out_pages_forget_scan_data_but_keep_guest_cards(self):
        """Les invités n'ont pas de compte : leurs cartons gardés ne doivent
        pas être effacés par les pages vues sans être connecté."""
        with open(finders.find("js/forget-scan.js"), encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn('"mesmogos-scan-"', body)
        self.assertNotIn('"mesmogos-cartes"', body)
        self.assertIn("forget-scan.js", self.client.get(reverse("accounts:login")).content.decode())
