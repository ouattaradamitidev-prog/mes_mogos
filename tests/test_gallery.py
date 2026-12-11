import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from events.models import EventMember, Guest
from gallery.models import Media

from .helpers import make_event, make_user

TMP = tempfile.mkdtemp()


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
        self.guest_user = make_user("0500000010")
        Guest.objects.create(event=self.event, user=self.guest_user, name="Koffi", phone=self.guest_user.phone, status="confirme")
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
        self.client.force_login(self.guest_user)
        self.assertContains(self.client.get(view), "pas encore en ligne")
        # Publication par l'organisateur.
        self.client.force_login(self.owner)
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"})
        # L'invité voit la photo ; le lien signé fonctionne.
        self.client.force_login(self.guest_user)
        resp = self.client.get(view)
        self.assertEqual(len(resp.context["albums"]), 1)
        thumb = resp.context["albums"][0][1][0]["thumb"]
        self.assertEqual(self.client.get(thumb).status_code, 200)
        # Un inconnu connecté ne voit ni la galerie ni le fichier, même avec le lien.
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(view).status_code, 302)
        self.assertEqual(self.client.get(thumb).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(thumb).status_code, 404)

    def test_hidden_photo_not_shown_to_guests(self):
        self.upload()
        m = Media.objects.get()
        self.client.force_login(self.owner)
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "toggle", "media": m.pk})
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"})
        self.client.force_login(self.guest_user)
        resp = self.client.get(reverse("gallery:view", args=[self.event.slug]))
        self.assertEqual(resp.context["albums"], [])

    def test_expired_link(self):
        self.upload()
        from gallery.views import media_url

        url = media_url(Media.objects.get(), "thumb")
        self.client.force_login(self.photographer)
        with override_settings(MEDIA_LINK_MAX_AGE=-1):
            self.assertEqual(self.client.get(url).status_code, 404)
