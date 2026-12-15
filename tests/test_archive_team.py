"""Archivage (suppression d'un événement payé, lecture seule), liens
d'équipe, co-organisateurs, récupération sans erreur, cache des cartons et
quota de stockage."""

import os
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from events import cards
from events.models import EventMember, Guest, MemberInvite, Payment, Plan
from gallery.models import Media

from .helpers import make_event, make_user, sms_memory
from .test_gallery import jpeg

TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP, SMS_BACKEND="memory")
class ArchiveTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="premium")
        self.guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000001", status="confirme")
        self.client.force_login(self.owner)
        self.client.get(reverse("gallery:upload", args=[self.event.slug]))
        album = self.event.albums.first()
        resp = self.client.post(
            reverse("gallery:upload_file", args=[self.event.slug]), {"album": album.pk, "file": jpeg()}
        )
        self.assertEqual(resp.status_code, 200)
        self.media = Media.objects.get()
        Payment.objects.create(
            event=self.event, plan=Plan.objects.get(code="premium"), payer=self.owner, amount=35000, status="paye"
        )

    def test_deleting_a_paid_event_erases_its_data(self):
        paths = [self.media.original.path, self.media.thumb.path]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("events:delete", args=[self.event.slug]), {"confirm": self.event.slug})
        self.event.refresh_from_db()
        self.guest.refresh_from_db()
        self.assertEqual(self.event.status, "archive")
        self.assertFalse(Media.objects.exists())
        self.assertFalse(any(os.path.exists(p) for p in paths))
        self.assertEqual(self.guest.name, "Invité")
        self.assertEqual(self.event.payments.count(), 1)  # comptabilité

    def test_archived_event_is_read_only(self):
        self.client.post(reverse("events:delete", args=[self.event.slug]), {"confirm": self.event.slug})
        resp = self.client.get(reverse("events:overview", args=[self.event.slug]))
        self.assertContains(resp, "Événement archivé")
        resp = self.client.post(reverse("events:publish", args=[self.event.slug]))
        self.assertContains(resp, "archivé", status_code=403)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "archive")
        album = self.event.albums.first()
        resp = self.client.post(
            reverse("gallery:upload_file", args=[self.event.slug]), {"album": album.pk, "file": jpeg()}
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Media.objects.exists())

    def test_quota_counts_reduced_versions(self):
        on_disk = sum(f.size for f in (self.media.original, self.media.web, self.media.thumb) if f)
        self.assertEqual(self.media.size, on_disk)
        self.assertGreater(self.media.size, self.media.original.size)


@sms_memory
class TeamTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="prestige")
        self.coorg = make_user("0700000002", "Yao")
        EventMember.objects.create(event=self.event, user=self.coorg, role="coorganisateur")
        self.url = reverse("events:members", args=[self.event.slug])

    def test_invite_link_works_once(self):
        invite = MemberInvite.objects.create(event=self.event, role="photographe", created_by=self.owner)
        first, second = make_user("0700000003", "Studio"), make_user("0700000004", "Autre")
        for user in (first, second):
            self.client.force_login(user)
            self.client.post(reverse("events:accept_invite", args=[invite.token]))
        self.assertTrue(EventMember.objects.filter(event=self.event, user=first).exists())
        self.assertFalse(EventMember.objects.filter(event=self.event, user=second).exists())

    def test_link_taken_between_page_load_and_confirmation(self):
        """Deux personnes ouvrent le lien en même temps : la seconde à valider
        est refusée, même si la page lui avait montré un lien libre."""
        invite = MemberInvite.objects.create(event=self.event, role="photographe", created_by=self.owner)
        late = make_user("0700000004", "Autre")
        self.client.force_login(late)
        stale = MemberInvite.objects.select_related("event").get(pk=invite.pk)  # lu libre
        MemberInvite.objects.filter(pk=invite.pk).update(used_by=self.coorg, used_at="2026-12-14T10:00:00Z")
        with patch("events.views_organizer.get_object_or_404", return_value=stale):
            resp = self.client.post(reverse("events:accept_invite", args=[invite.token]), follow=True)
        self.assertContains(resp, "déjà été utilisé")
        self.assertFalse(EventMember.objects.filter(event=self.event, user=late).exists())

    def test_only_the_owner_names_coorganizers(self):
        self.client.force_login(self.coorg)
        choices = [v for v, _ in self.client.get(self.url).context["form"].fields["role"].choices]
        self.assertNotIn("coorganisateur", choices)
        self.client.post(self.url, {"role": "coorganisateur"})
        self.assertFalse(MemberInvite.objects.exists())
        self.client.force_login(self.owner)
        self.client.post(self.url, {"role": "coorganisateur"})
        self.assertTrue(MemberInvite.objects.filter(role="coorganisateur").exists())

    def test_old_coorganizer_link_from_a_coorganizer_is_refused(self):
        invite = MemberInvite.objects.create(event=self.event, role="coorganisateur", created_by=self.coorg)
        newcomer = make_user("0700000005", "Nouveau")
        self.client.force_login(newcomer)
        resp = self.client.post(reverse("events:accept_invite", args=[invite.token]), follow=True)
        self.assertContains(resp, "Seul l&#x27;organisateur principal")
        self.assertFalse(EventMember.objects.filter(user=newcomer).exists())


@sms_memory
class RecoveryOutageTests(TestCase):
    def test_mail_outage_does_not_reveal_the_account(self):
        from django.utils import timezone

        user = make_user("0700000001", "Awa Koné")
        user.email, user.email_verified_at = "awa@example.com", timezone.now()
        user.save()
        with patch("accounts.recovery.send_mail", side_effect=ConnectionError("SMTP")), self.assertLogs("mesmogos", "ERROR"):
            known = self.client.post(reverse("accounts:recovery"), {"phone": "0700000001"})
        unknown = self.client.post(reverse("accounts:recovery"), {"phone": "0700000009"})
        self.assertEqual((known.status_code, known.url), (unknown.status_code, unknown.url))


@override_settings(SMS_BACKEND="memory")
class CardCacheTests(TestCase):
    def setUp(self):
        from django.core.cache import caches

        caches["cards"].clear()
        owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(owner, plan="premium")
        self.guest = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000001", status="confirme")
        self.guest.ceremonies.set(self.event.ceremonies.all())

    def test_card_is_drawn_once_until_something_changes(self):
        real = cards.render_card
        with patch("events.cards.render_card", side_effect=real) as render:
            first = cards.card_png(Guest.objects.get(pk=self.guest.pk))
            again = cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 1)
            self.assertEqual(first, again)
            Guest.objects.filter(pk=self.guest.pk).update(table="12")
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 2)
            ceremony = self.event.ceremonies.first()
            ceremony.venue = "Salle des fêtes de Cocody"
            ceremony.save()
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 3)

    def test_opening_or_notifying_does_not_redraw(self):
        from django.utils import timezone

        real = cards.render_card
        with patch("events.cards.render_card", side_effect=real) as render:
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            Guest.objects.filter(pk=self.guest.pk).update(
                device_hash="x" * 64, opened_at=timezone.now(), gallery_notified_at=timezone.now()
            )
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 1)
            # Nouveau QR code (carton déplacé) : redessiné.
            Guest.objects.get(pk=self.guest.pk).new_qr()
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 2)

    def test_cache_is_on_disk_and_expired_cards_are_purged(self):
        import os
        import time

        from django.conf import settings

        cards.card_png(Guest.objects.get(pk=self.guest.pk))
        location = settings.CACHES["cards"]["LOCATION"]
        files = [e.path for e in os.scandir(location) if e.name.endswith(".djcache")]
        self.assertTrue(files)
        old = time.time() - cards.CARD_CACHE_SECONDS - 60
        for f in files:
            os.utime(f, (old, old))
        self.assertGreaterEqual(cards.purge_card_cache(), len(files))
        self.assertFalse([e for e in os.scandir(location) if e.path in files])

    def test_replaced_cover_with_the_same_name_redraws(self):
        import time

        real = cards.render_card
        with self.settings(MEDIA_ROOT=TMP), patch("events.cards.render_card", side_effect=real) as render:
            self.event.cover.save("c.jpg", ContentFile(jpeg().read()), save=True)
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            name = self.event.cover.name
            time.sleep(0.05)
            with open(self.event.cover.path, "wb") as fh:
                fh.write(jpeg().read() + b"\0")  # même nom, autre contenu
            self.assertEqual(self.event.cover.name, name)
            cards.card_png(Guest.objects.get(pk=self.guest.pk))
            self.assertEqual(render.call_count, 2)
