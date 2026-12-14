"""Galerie publiée une seule fois, suppression des fichiers, archive ZIP,
rappels uniques et liste d'invités plafonnée."""

import io
import os
import shutil
import tempfile
import zipfile
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.sms import MemoryBackend
from events.models import Ceremony, EventMember, Guest, GuestCeremony
from gallery.models import Media

from .helpers import make_event, make_user
from .test_gallery import jpeg

TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class GalleryCleanupTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        MemoryBackend.outbox.clear()
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="premium")
        for i in range(3):
            Guest.objects.create(event=self.event, name=f"Invité {i}", phone=f"+22505000000{i}", status="confirme")
        photographer = make_user("0700000002", "Studio")
        EventMember.objects.create(event=self.event, user=photographer, role="photographe")
        self.client.force_login(photographer)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        self.album = self.event.albums.first()
        self.client.post(reverse("gallery:upload_file", args=[self.event.slug]), {"album": self.album.pk, "file": jpeg()})
        self.media = Media.objects.get()
        self.client.force_login(self.owner)
        self.manage = reverse("gallery:manage", args=[self.event.slug])

    def paths(self, media):
        return [f.path for f in (media.original, media.web, media.thumb)]

    def test_guests_notified_only_once_and_retention_not_reset(self):
        self.client.post(self.manage, {"action": "publish"})
        call_command("send_gallery_sms", stdout=StringIO())
        self.assertEqual(len(MemoryBackend.outbox), 3)
        self.event.refresh_from_db()
        first = self.event.gallery_first_published_at
        for _ in range(3):
            self.client.post(self.manage, {"action": "unpublish"})
            self.client.post(self.manage, {"action": "publish"})
            call_command("send_gallery_sms", stdout=StringIO())
        self.event.refresh_from_db()
        self.assertEqual(len(MemoryBackend.outbox), 3)  # aucun nouveau SMS
        self.assertTrue(self.event.gallery_published)
        self.assertEqual(self.event.gallery_first_published_at, first)  # conservation inchangée

    def test_purge_still_happens_after_unpublishing(self):
        self.client.post(self.manage, {"action": "publish"})
        self.client.post(self.manage, {"action": "unpublish"})
        type(self.event).objects.filter(pk=self.event.pk).update(
            gallery_first_published_at=timezone.now() - timedelta(days=400)
        )
        call_command("purge_expired", stdout=StringIO())
        self.assertFalse(Media.objects.exists())

    def test_delete_photo_removes_files(self):
        paths = self.paths(self.media)
        self.assertTrue(all(os.path.exists(p) for p in paths))
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(self.manage, {"action": "delete", "media": self.media.pk}, HTTP_HX_REQUEST="true")
        self.assertEqual(resp.content, b"")
        self.assertFalse(Media.objects.exists())
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_photographer_cannot_delete(self):
        self.client.force_login(EventMember.objects.get(role="photographe").user)
        resp = self.client.post(self.manage, {"action": "delete", "media": self.media.pk})
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(Media.objects.exists())

    def test_deleting_event_removes_its_files(self):
        paths = self.paths(self.media)
        self.event.cover.save("couv.jpg", jpeg(), save=True)
        paths.append(self.event.cover.path)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("events:delete", args=[self.event.slug]), {"confirm": self.event.slug})
        self.assertFalse(type(self.event).objects.filter(pk=self.event.pk).exists())
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_zip_names_are_sanitized(self):
        self.album.title = "../../Windows/System32"
        self.album.save()
        Media.objects.filter(pk=self.media.pk).update(original_name="../../evil.exe")
        resp = self.client.get(reverse("gallery:zip", args=[self.event.slug]))
        data = b"".join(resp.streaming_content)  # lu jusqu'au bout : fichier refermé
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertEqual(len(names), 1)
        self.assertNotIn("..", names[0])
        self.assertTrue(names[0].endswith(".jpg"))
        self.assertTrue(names[0].startswith("windowssystem32/"))


@override_settings(SMS_BACKEND="memory")
class ReminderTests(TestCase):
    def test_reminder_sent_once_even_if_command_runs_twice(self):
        MemoryBackend.outbox.clear()
        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner, plan="premium")
        ceremony = Ceremony.objects.filter(event=event).first()
        ceremony.date = timezone.localdate() + timedelta(days=1)
        ceremony.save()
        guest = Guest.objects.create(event=event, name="Koffi", phone="+2250500000010", status="confirme")
        GuestCeremony.objects.create(guest=guest, ceremony=ceremony)
        call_command("send_reminders", stdout=StringIO())
        call_command("send_reminders", stdout=StringIO())
        self.assertEqual(sum(1 for p, m in MemoryBackend.outbox if m.startswith("Rappel")), 1)

    def test_provider_error_is_retried_and_does_not_stop_the_others(self):
        from unittest.mock import patch

        from accounts.sms import MemoryBackend as Memory

        MemoryBackend.outbox.clear()
        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner, plan="premium")
        ceremony = Ceremony.objects.filter(event=event).first()
        ceremony.date = timezone.localdate() + timedelta(days=1)
        ceremony.save()
        for i, phone in enumerate(["+2250500000010", "+2250500000011"]):
            guest = Guest.objects.create(event=event, name=f"Invité {i}", phone=phone, status="confirme")
            GuestCeremony.objects.create(guest=guest, ceremony=ceremony)
        real_send = Memory.send

        def flaky(backend, phone, message):
            if phone.endswith("10"):
                raise ConnectionError("fournisseur indisponible")
            return real_send(backend, phone, message)

        with patch.object(Memory, "send", flaky), self.assertLogs("mesmogos", "ERROR"):
            call_command("send_reminders", stdout=StringIO(), stderr=StringIO())
        self.assertEqual([p for p, m in MemoryBackend.outbox], ["+2250500000011"])  # l'autre est parti
        call_command("send_reminders", stdout=StringIO())  # fournisseur revenu
        self.assertEqual(sorted(p for p, m in MemoryBackend.outbox), ["+2250500000010", "+2250500000011"])


class GuestListCapTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="decouverte")  # 50 invités -> 100 lignes
        self.client.force_login(self.owner)

    def test_bulk_import_stops_at_the_cap(self):
        lines = "\n".join(f"Invité {i}, 05{i:08d}" for i in range(120))
        self.client.post(reverse("events:guests_bulk", args=[self.event.slug]), {"lines": lines})
        self.assertEqual(self.event.guests.count(), 100)

    def test_bulk_import_line_limit(self):
        lines = "\n".join(f"Invité {i}, 05{i:08d}" for i in range(1001))
        resp = self.client.post(reverse("events:guests_bulk", args=[self.event.slug]), {"lines": lines})
        self.assertContains(resp, "1000 lignes au plus")
        self.assertEqual(self.event.guests.count(), 0)

    def test_unlimited_plan_has_no_cap(self):
        event = make_event(self.owner, plan="prestige", title="Grande fête")
        self.assertIsNone(event.guest_list_cap())
        self.assertFalse(event.guest_list_full(adding=10_000))


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class UploadRobustnessTests(TestCase):
    """Photos abîmées ou trop grandes, archive de la galerie."""

    def setUp(self):
        self.owner = make_user("0700000001")
        self.event = make_event(self.owner, plan="premium")
        self.client.force_login(self.owner)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        self.album = self.event.albums.first()
        self.url = reverse("gallery:upload_file", args=[self.event.slug])

    def files_on_disk(self):
        return sum(len(files) for _, _, files in os.walk(TMP))

    def send(self, data, name="photo.jpg"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.client.post(self.url, {"album": self.album.pk, "file": SimpleUploadedFile(name, data, "image/jpeg")})

    def test_truncated_photo_is_refused_without_leftover_files(self):
        """Envoi coupé par le réseau : refus clair (4xx, donc pas de nouvel
        essai automatique) et aucun fichier orphelin sur le disque."""
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (800, 600), (200, 30, 30)).save(buf, "JPEG")
        before = self.files_on_disk()
        resp = self.send(buf.getvalue()[:-400])
        self.assertEqual(resp.status_code, 422)
        self.assertIn("incomplète", resp.json()["error"])
        self.assertEqual(Media.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), before)

    def test_too_large_photo_has_a_clear_message(self):
        from unittest.mock import patch

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (400, 300)).save(buf, "PNG")
        with patch("gallery.images.MAX_OTHER_PIXELS", 400 * 300 - 1):
            resp = self.send(buf.getvalue(), "photo.png")
        self.assertEqual(resp.status_code, 422)
        self.assertIn("trop grande", resp.json()["error"])

    def test_big_jpeg_is_reduced(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (6000, 4000), (10, 120, 200)).save(buf, "JPEG")
        self.assertEqual(self.send(buf.getvalue()).status_code, 200)
        media = Media.objects.get()
        with media.web.open("rb") as fh, Image.open(fh) as web:
            self.assertEqual(max(web.size), 1600)

    def test_zip_is_streamed_and_complete(self):
        payloads = []
        for n in range(3):
            data = jpeg().read()
            payloads.append(data)
            self.assertEqual(self.send(data, f"p{n}.jpg").status_code, 200)
        resp = self.client.get(reverse("gallery:zip", args=[self.event.slug]))
        self.assertTrue(resp.streaming)
        self.assertEqual(resp["X-Accel-Buffering"], "no")
        archive = zipfile.ZipFile(io.BytesIO(b"".join(resp.streaming_content)))
        self.assertIsNone(archive.testzip())  # sommes de contrôle correctes
        self.assertEqual(sorted(archive.read(n) for n in archive.namelist()), sorted(payloads))


@override_settings(SMS_BACKEND="memory")
class BulkImportTests(TestCase):
    """Import en masse : une transaction, des insertions groupées."""

    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="premium")
        self.client.force_login(self.owner)
        self.url = reverse("events:guests_bulk", args=[self.event.slug])

    def test_few_queries_whatever_the_size(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        lines = "\n".join(f"Invité {i}, 05{i:08d}" for i in range(300))
        with CaptureQueriesContext(connection) as q:
            self.client.post(self.url, {"lines": lines})
        self.assertEqual(self.event.guests.count(), 300)
        n_ceremonies = self.event.ceremonies.count()
        self.assertEqual(GuestCeremony.objects.filter(guest__event=self.event).count(), 300 * n_ceremonies)
        self.assertLess(len(q), 30)  # au lieu d'environ 6 par ligne

    def test_duplicates_and_precise_phone_message(self):
        Guest.objects.create(event=self.event, name="Déjà là", phone="+2250500000001")
        lines = "Déjà là, 05 00 00 00 01\nKoffi, 05 00 00 00 02\nKoffi bis, 0500000002\nFixe, 27 22 44 55 66"
        resp = self.client.post(self.url, {"lines": lines}, follow=True)
        self.assertContains(resp, "Ligne 1 : numéro déjà dans la liste")
        self.assertContains(resp, "Ligne 3 : numéro déjà dans la liste")
        self.assertContains(resp, "Ligne 4 : Indiquez un numéro de mobile")
        self.assertEqual(sorted(self.event.guests.values_list("name", flat=True)), ["Déjà là", "Koffi"])

    def test_all_or_nothing(self):
        from unittest.mock import patch

        lines = "\n".join(f"Invité {i}, 05{i:08d}" for i in range(20))
        with patch("events.views_organizer.GuestCeremony.objects.bulk_create", side_effect=RuntimeError("panne")):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, {"lines": lines})
        self.assertEqual(self.event.guests.count(), 0)  # rien d'enregistré à moitié


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class RetentionTests(TestCase):
    """Événements sans galerie : archivés 3 mois après la dernière cérémonie."""

    def setUp(self):
        from datetime import date

        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="decouverte")
        self.event.ceremonies.update(date=None)
        Ceremony.objects.filter(pk=self.event.ceremonies.first().pk).update(date=date(2026, 3, 1))
        self.guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000001", status="confirme")

    def purge(self):
        out = StringIO()
        call_command("purge_expired", stdout=out)
        self.event.refresh_from_db()
        return out.getvalue()

    def test_kept_until_three_months_after_the_last_ceremony(self):
        from datetime import datetime
        from unittest.mock import patch

        tz = timezone.get_current_timezone()
        with patch("django.utils.timezone.now", return_value=datetime(2026, 5, 31, 23, 0, tzinfo=tz)):
            self.purge()
        self.assertEqual(self.event.status, "publie")
        with patch("django.utils.timezone.now", return_value=datetime(2026, 6, 2, 1, 0, tzinfo=tz)):
            self.purge()
        self.assertEqual(self.event.status, "archive")
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.name, "Invité")
        self.assertEqual((self.guest.phone, self.guest.device_hash), ("", ""))

    def test_cover_and_card_image_are_deleted(self):
        from django.core.files.base import ContentFile

        from .test_gallery import jpeg

        self.event.cover.save("c.jpg", ContentFile(jpeg().read()), save=False)
        self.event.custom_card.save("k.jpg", ContentFile(jpeg().read()), save=True)
        paths = [self.event.cover.path, self.event.custom_card.path]
        with self.captureOnCommitCallbacks(execute=True):
            self.purge()
        self.assertFalse(self.event.cover)
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_archived_events_are_not_processed_again(self):
        self.purge()
        self.assertEqual(self.event.status, "archive")
        self.assertIn("0 événement(s) expiré(s)", self.purge())

    def test_undated_event_kept_a_year(self):
        self.event.ceremonies.update(date=None)
        type(self.event).objects.filter(pk=self.event.pk).update(created_at=timezone.now() - timedelta(days=300))
        self.purge()
        self.assertEqual(self.event.status, "publie")
        type(self.event).objects.filter(pk=self.event.pk).update(created_at=timezone.now() - timedelta(days=370))
        self.purge()
        self.assertEqual(self.event.status, "archive")

    def test_legal_page_states_the_rule(self):
        self.assertContains(self.client.get(reverse("legal")), "3 mois après la dernière cérémonie")
