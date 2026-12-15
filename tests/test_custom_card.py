from unittest.mock import patch
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from events.models import Guest, GuestCeremony, Plan

from .helpers import make_event, make_user, open_link

TMP = tempfile.mkdtemp()
BG = (250, 235, 200)


def card_file(size=(1200, 1700), fmt="PNG", name="carton.png"):
    buf = io.BytesIO()
    Image.new("RGB", size, BG).save(buf, fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f"image/{fmt.lower()}")


def dark_pixels(img, box):
    region = img.crop(box).convert("L")
    return sum(1 for p in region.get_flattened_data() if p < 60)


@override_settings(MEDIA_ROOT=TMP)
class CustomCardTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("0700000001")
        self.event = make_event(self.owner)  # formule Essentiel : QR codes inclus
        self.url = reverse("events:card_design", args=[self.event.slug])
        self.client.force_login(self.owner)

    def test_page_lists_the_programme_to_check_the_card(self):
        from datetime import date, time

        reception = self.event.ceremonies.get(name="Réception")
        reception.date, reception.time, reception.venue = date(2027, 1, 10), time(19, 30), "Espace Latrille Events"
        reception.save()
        resp = self.client.get(self.url)
        self.assertContains(resp, "Vérifiez que votre carton indique les mêmes dates et lieux")
        self.assertContains(resp, "dimanche 10 janvier 2027 à 19h30, Espace Latrille Events")

    def upload(self, f):
        return self.client.post(self.url, {"action": "upload", "custom_card": f})

    def guest_card(self):
        guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250500000010", status="confirme")
        GuestCeremony.objects.create(guest=guest, ceremony=self.event.ceremonies.first())
        self.guest = guest
        self.client.logout()
        open_link(self.client, guest)  # le téléphone de l'invité
        resp = self.client.get(reverse("events:card_file", args=[guest.link_token, "png"]))
        self.assertEqual(resp.status_code, 200)
        return Image.open(io.BytesIO(resp.content))

    def test_upload_then_guest_card_has_qr_where_placed(self):
        self.assertRedirects(self.upload(card_file()), self.url)
        self.event.refresh_from_db()
        self.assertTrue(self.event.custom_card)
        # QR en haut à gauche, nom désactivé.
        self.client.post(self.url, {
            "action": "place", "qr_x": 25, "qr_y": 20, "qr_size": 30,
            "name_x": 50, "name_y": 60, "name_size": 4.5, "name_color": "#222222",
        })
        img = self.guest_card()
        self.assertEqual(img.size, (1200, 1700))  # le carton de l'organisateur, pas un modèle
        side = 360  # 30 % de 1200
        cx, cy = 300, 340
        qr_box = (cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2)
        self.assertGreater(dark_pixels(img, qr_box), 5000)
        # Ailleurs, le fond est intact (pas de nom, pas de QR).
        self.assertEqual(dark_pixels(img, (700, 800, 1100, 1200)), 0)
        self.assertEqual(img.getpixel((1100, 100))[:3], BG)

    def test_guest_name_is_written(self):
        self.upload(card_file())
        self.client.post(self.url, {
            "action": "place", "qr_x": 50, "qr_y": 85, "qr_size": 20,
            "print_guest_name": "on", "name_x": 50, "name_y": 40, "name_size": 6, "name_color": "#000000",
        })
        img = self.guest_card()
        self.assertGreater(dark_pixels(img, (200, 560, 1000, 800)), 500)

    def test_pdf_download(self):
        self.upload(card_file())
        self.guest_card()  # ouvre le lien de l'invité
        resp = self.client.get(reverse("events:card_file", args=[self.guest.link_token, "pdf"]))
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_free_plan_card_has_no_qr(self):
        self.event.plan = Plan.objects.get(code="decouverte")
        self.event.save()
        self.upload(card_file())
        self.client.post(self.url, {
            "action": "place", "qr_x": 25, "qr_y": 20, "qr_size": 30,
            "name_x": 50, "name_y": 60, "name_size": 4.5, "name_color": "#222222",
        })
        img = self.guest_card()
        self.assertEqual(dark_pixels(img, (120, 160, 480, 520)), 0)

    def test_rejects_bad_files(self):
        resp = self.upload(card_file(size=(300, 400)))
        self.assertContains(resp, "trop petite")
        with patch("events.forms.CustomCardUploadForm.MAX_PIXELS", 600 * 900 - 1):
            self.assertContains(self.upload(card_file(size=(600, 900))), "Image trop grande")
        resp = self.upload(SimpleUploadedFile("carton.pdf", b"%PDF-1.4 faux", content_type="application/pdf"))
        self.assertEqual(resp.status_code, 200)
        self.event.refresh_from_db()
        self.assertFalse(self.event.custom_card)

    def test_replacing_deletes_old_file(self):
        self.upload(card_file())
        self.event.refresh_from_db()
        old = self.event.custom_card.name
        self.upload(card_file(name="nouveau.png"))
        self.event.refresh_from_db()
        self.assertNotEqual(self.event.custom_card.name, old)
        self.assertFalse(self.event.custom_card.storage.exists(old))

    def test_preview_and_isolation(self):
        self.upload(card_file())
        self.assertEqual(self.client.get(reverse("events:card_preview", args=[self.event.slug]))["Content-Type"], "image/png")
        other = make_user("0700000002")
        self.client.force_login(other)
        for name in ["card_design", "custom_card_image", "card_preview"]:
            self.assertEqual(self.client.get(reverse(f"events:{name}", args=[self.event.slug])).status_code, 404, name)
