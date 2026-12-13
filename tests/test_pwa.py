"""Application installable (PWA) : manifest, icônes, service worker du site,
page hors ligne."""

import json

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .helpers import make_user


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

    def test_service_worker_registered_only_for_signed_in_users(self):
        self.assertNotIn("data-sw-url", self.client.get(reverse("accounts:login")).content.decode())
        self.client.force_login(make_user("0700000001", "Awa Koné"))
        html = self.client.get(reverse("events:my_invitations")).content.decode()
        self.assertIn('data-sw-url="/sw.js"', html)
        self.assertIn('id="install-app"', html)

    def test_offline_page_has_nothing_personal(self):
        """Gardée sur le téléphone à l'installation : ni nom, ni jeton."""
        self.client.force_login(make_user("0700000001", "Awa Koné"))
        html = self.client.get(reverse("offline")).content.decode()
        self.assertIn("Vous êtes hors ligne", html)
        self.assertNotIn("Awa", html)
        self.assertNotIn("csrfmiddlewaretoken", html)
        self.assertNotIn("forget-scan.js", html)  # n'effacerait pas les cartons hors ligne

    def test_logged_out_pages_forget_saved_cards(self):
        with open(finders.find("js/forget-scan.js"), encoding="utf-8") as fh:
            self.assertIn('"mesmogos-cartes"', fh.read())
        self.assertIn("forget-scan.js", self.client.get(reverse("accounts:login")).content.decode())
