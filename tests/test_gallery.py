import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from events.models import EventMember, Guest
from gallery.models import Media

from .helpers import make_event, make_user, open_link

TMP = tempfile.mkdtemp()


def consume(response):
    """Lit un fichier servi jusqu'au bout, ce qui le referme. Ne jamais
    appeler response.close() directement dans un test : Django y voit la fin
    de la requête et ferme la connexion à la base (PostgreSQL en échoue)."""
    return b"".join(response.streaming_content)


def jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1600), (200, 120, 50)).save(buf, "JPEG")
    return SimpleUploadedFile("photo.jpg", buf.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class GalleryTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("0700000001")
        self.event = make_event(self.owner, plan="premium")
        self.photographer = make_user("0700000002", "Studio Lumière")
        EventMember.objects.create(event=self.event, user=self.photographer, role="photographe")
        self.guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000010", status="confirme")
        self.guest_phone = Client()
        open_link(self.guest_phone, self.guest)
        self.guest_view = reverse("events:guest_gallery", args=[self.guest.link_token])
        self.stranger = make_user("0500000099")

    def upload(self):
        self.client.force_login(self.photographer)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))  # crée les albums
        album = self.event.albums.first()
        return self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": album.pk, "file": jpeg()})

    def test_upload_builds_light_versions(self):
        self.assertEqual(self.upload().status_code, 200)
        m = Media.objects.get()
        with Image.open(m.web.path) as img:
            self.assertLessEqual(max(img.size), 1600)

    def test_free_plan_has_no_gallery(self):
        self.event.plan = type(self.event.plan).objects.get(code="essentiel")
        self.event.save()
        album = self.event.albums.create(title="Réception")
        self.client.force_login(self.photographer)
        resp = self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": album.pk, "file": jpeg()})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Media.objects.count(), 0)

    def test_access_rules(self):
        self.upload()
        view = reverse("gallery:view", args=[self.event.slug])
        # Pas encore publiée : l'invité attend.
        self.assertContains(self.guest_phone.get(self.guest_view), "pas encore en ligne")
        # Publication par l'organisateur.
        self.client.force_login(self.owner)
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"})
        # L'invité voit la photo depuis son lien ; le lien signé fonctionne.
        resp = self.guest_phone.get(self.guest_view)
        self.assertEqual(len(resp.context["albums"]), 1)
        thumb = resp.context["albums"][0][1][0]["thumb"]
        resp = self.guest_phone.get(thumb)
        consume(resp)
        self.assertEqual(resp.status_code, 200)
        # Un inconnu connecté ne voit ni la galerie ni le fichier, même avec le lien.
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(view).status_code, 404)
        self.assertEqual(self.client.get(thumb).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(thumb).status_code, 404)
        # Un autre téléphone avec le lien de l'invité non plus.
        self.assertEqual(Client().get(self.guest_view).status_code, 403)

    def test_hidden_photo_not_shown_to_guests(self):
        self.upload()
        m = Media.objects.get()
        self.client.force_login(self.owner)
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "toggle", "media": m.pk})
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"})
        resp = self.guest_phone.get(self.guest_view)
        self.assertEqual(resp.context["albums"], [])

    def test_expired_link(self):
        self.upload()
        from gallery.views import media_url

        url = media_url(Media.objects.get(), "thumb")
        self.client.force_login(self.photographer)
        with override_settings(MEDIA_LINK_MAX_AGE=-1):
            self.assertEqual(self.client.get(url).status_code, 404)


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class UploadSafetyTests(TestCase):
    """Un fichier déposé n'est accepté et servi que d'après son contenu réel."""

    def setUp(self):
        owner = make_user("0700000001")
        self.event = make_event(owner, plan="prestige")  # vidéos incluses
        self.photographer = make_user("0700000002", "Studio Lumière")
        EventMember.objects.create(event=self.event, user=self.photographer, role="photographe")
        self.client.force_login(self.photographer)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        self.album = self.event.albums.first()

    def send(self, name, content, content_type):
        f = SimpleUploadedFile(name, content, content_type=content_type)
        return self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": self.album.pk, "file": f})

    def test_html_announced_as_video_is_refused(self):
        resp = self.send("piege.html", b"<html><script>alert(document.cookie)</script></html>", "video/mp4")
        self.assertEqual(resp.status_code, 415)
        self.assertEqual(Media.objects.count(), 0)

    def test_real_video_is_stored_with_its_true_extension(self):
        mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 64
        resp = self.send("piege.html", mp4, "text/html")  # nom et type annoncé trompeurs
        self.assertEqual(resp.status_code, 200)
        media = Media.objects.get()
        self.assertEqual(media.kind, Media.Kind.VIDEO)
        self.assertTrue(media.original.name.endswith(".mp4"))

    def test_photo_extension_comes_from_its_content(self):
        buf = io.BytesIO()
        Image.new("RGB", (800, 600)).save(buf, "PNG")
        self.assertEqual(self.send("photo.html", buf.getvalue(), "image/png").status_code, 200)
        self.assertTrue(Media.objects.get().original.name.endswith(".png"))

    def test_media_served_with_safe_headers(self):
        self.send("photo.jpg", jpeg().read(), "image/jpeg")
        media = Media.objects.get()
        from gallery.views import media_url

        resp = self.client.get(media_url(media, "original"))
        consume(resp)
        self.assertEqual(resp["Content-Type"], "image/jpeg")
        self.assertIn("sandbox", resp["Content-Security-Policy"])
        # Un ancien fichier au type inattendu est téléchargé, jamais affiché.
        shutil.copy(media.original.path, media.original.path.replace(".jpg", ".html"))
        Media.objects.filter(pk=media.pk).update(original=media.original.name.replace(".jpg", ".html"))
        media.refresh_from_db()
        resp = self.client.get(media_url(media, "original"))
        consume(resp)
        self.assertEqual(resp["Content-Type"], "application/octet-stream")
        self.assertTrue(resp["Content-Disposition"].startswith("attachment"))
