"""Plusieurs clients en même temps : travail lent en arrière-plan, fichiers
envoyés par nginx, plafonds propres à chaque événement, page de santé."""

import shutil
import tempfile
from datetime import timedelta
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import PhoneCode
from accounts.sms import MemoryBackend
from events.models import EventMember, Guest
from gallery.models import Media
from gallery.tasks import build_media_variants

from .helpers import make_event, make_user, open_link, sms_memory
from .test_gallery import jpeg

TMP = tempfile.mkdtemp()
DUMMY_TASKS = {"default": {"BACKEND": "django.tasks.backends.dummy.DummyBackend"}}


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class BackgroundPhotoTests(TestCase):
    """Les versions réduites d'une photo sont faites par le worker."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        owner = make_user("0700000001")
        self.event = make_event(owner, plan="premium")
        photographer = make_user("0700000002", "Studio Lumière")
        EventMember.objects.create(event=self.event, user=photographer, role="photographe")
        self.client.force_login(photographer)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        self.album = self.event.albums.first()

    def upload(self, **extra):
        data = {"album": self.album.pk, "file": jpeg(), **extra}
        return self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), data)

    @override_settings(TASKS=DUMMY_TASKS)
    def test_upload_answers_before_the_photo_is_processed(self):
        resp = self.upload(watermark="1")
        self.assertEqual(resp.status_code, 200)
        media = Media.objects.get()
        self.assertFalse(media.ready)
        self.assertFalse(media.thumb)
        self.assertEqual(media.watermark, "Studio Lumière")
        # Pas encore montrée aux invités.
        self.event.gallery_published_at = timezone.now()
        self.event.save()
        guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000010", status="confirme")
        open_link(self.client, guest)
        page = self.client.get(reverse("events:guest_gallery", args=[guest.link_token]))
        self.assertNotContains(page, "<img src=")
        # Le worker la prépare.
        self.assertTrue(build_media_variants.call(media.pk))
        media.refresh_from_db()
        self.assertTrue(media.ready and media.thumb and media.web)
        self.assertGreater(media.size, media.original.size)

    def test_without_worker_locally_the_photo_is_ready_at_once(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertTrue(Media.objects.get().ready)

    def test_truncated_photo_is_refused_at_upload(self):
        good = jpeg().read()
        from django.core.files.uploadedfile import SimpleUploadedFile

        cut = SimpleUploadedFile("coupee.jpg", good[: len(good) // 2], content_type="image/jpeg")
        resp = self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": self.album.pk, "file": cut})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(Media.objects.count(), 0)

    @override_settings(TASKS=DUMMY_TASKS)
    def test_photo_deleted_while_processing_leaves_no_files(self):
        self.upload()
        media = Media.objects.get()
        Media.objects.filter(pk=media.pk).delete()
        self.assertFalse(build_media_variants.call(media.pk))

    @override_settings(TASKS=DUMMY_TASKS)
    def test_stuck_photos_are_requeued_at_night(self):
        self.upload()
        Media.objects.update(created_at=timezone.now() - timedelta(hours=2))
        out = StringIO()
        call_command("purge_expired", stdout=out)
        self.assertIn("1 photo(s) en préparation remise(s) dans la file.", out.getvalue())


@override_settings(MEDIA_ROOT=TMP)
class AcceleratedFileTests(TestCase):
    """En production, Django vérifie l'accès puis nginx envoie le fichier."""

    def setUp(self):
        owner = make_user("0700000001")
        self.event = make_event(owner, plan="premium")
        self.client.force_login(owner)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        album = self.event.albums.first()
        self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": album.pk, "file": jpeg()})
        self.media = Media.objects.get()

    @override_settings(MEDIA_ACCEL_PREFIX="/fichiers-internes/")
    def test_media_is_handed_to_nginx(self):
        from gallery.views import media_url

        resp = self.client.get(media_url(self.media, "web"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["X-Accel-Redirect"], "/fichiers-internes/" + self.media.web.name)
        self.assertEqual(resp["Content-Type"], "image/jpeg")
        self.assertEqual(resp.content, b"")

    def test_without_nginx_django_sends_the_file(self):
        from gallery.views import media_url

        resp = self.client.get(media_url(self.media, "web"))
        self.assertNotIn("X-Accel-Redirect", resp)
        self.assertTrue(b"".join(resp.streaming_content))


@sms_memory
class PerEventSmsCapTests(TestCase):
    """Un grand événement n'épuise pas les codes SMS des autres clients."""

    def setUp(self):
        MemoryBackend.outbox.clear()
        self.big = make_event(make_user("0700000001"), plan="premium")
        self.other = make_event(make_user("0700000002"), plan="premium", title="Baptême de Léa")
        for i in range(3):
            Guest.objects.create(event=self.big, name=f"Invité {i}", phone=f"+22505000000{i}0", status="en_attente")
        Guest.objects.create(event=self.other, name="Léa", phone="+2250500000099", status="en_attente")

    def join(self, event, phone):
        self.client.cookies.clear()
        return self.client.post(reverse("events:join", args=[event.share_token]), {"phone": phone})

    @override_settings(GUEST_SMS_CODES_PER_EVENT_MIN=2, GUEST_SMS_CODES_PER_GUEST=0)
    def test_cap_is_per_event(self):
        self.assertRedirects(self.join(self.big, "0500000000"), reverse("events:join_verify", args=[self.big.share_token]))
        self.join(self.big, "0500000010")
        resp = self.join(self.big, "0500000020")
        self.assertContains(resp, "Trop de codes demandés")
        self.assertEqual(PhoneCode.objects.filter(event=self.big).count(), 2)
        # L'autre événement n'est pas touché.
        self.assertRedirects(self.join(self.other, "0500000099"), reverse("events:join_verify", args=[self.other.share_token]))

    def test_codes_are_sent_through_the_task_queue(self):
        self.join(self.big, "0500000000")
        self.assertEqual(len(MemoryBackend.outbox), 1)
        self.assertEqual(PhoneCode.objects.get().event, self.big)


class HealthCheckTests(TestCase):
    def test_health_page_answers_for_any_host(self):
        resp = self.client.get("/sante/", HTTP_HOST="10.0.0.5:8000")
        self.assertEqual((resp.status_code, resp.content), (200, b"ok"))


class LoadTestSessionTests(TestCase):
    @override_settings(DEBUG=False)
    def test_refused_without_test_server_flag(self):
        event = make_event(make_user("0700000001"))
        with self.assertRaises(CommandError):
            call_command("loadtest_session", event.slug, stdout=StringIO())

    def test_prints_a_working_session(self):
        event = make_event(make_user("0700000001"))
        out = StringIO()
        call_command("loadtest_session", event.slug, "--serveur-de-test", stdout=out)
        session = out.getvalue().split("MM_SESSION=")[1].split()[0]
        self.client.cookies["sessionid"] = session
        self.assertEqual(self.client.get(reverse("events:overview", args=[event.slug])).status_code, 200)
