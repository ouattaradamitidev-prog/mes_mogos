"""Liens personnels des invités : sans compte, liés au premier téléphone."""

from io import StringIO
from urllib.parse import unquote

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.sms import MemoryBackend
from events.guest_links import DEVICE_COOKIE
from events.models import EventMember, Guest, GuestCeremony

from .helpers import make_event, make_user, open_link, sms_memory


class PersonalLinkTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner)
        self.reception = self.event.ceremonies.get(name="Réception")
        self.guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250500000010")
        GuestCeremony.objects.create(guest=self.guest, ceremony=self.reception)
        self.url = reverse("events:invitation", args=[self.guest.link_token])

    def test_first_visit_does_not_bind_the_link(self):
        """WhatsApp ouvre le lien pour fabriquer l'aperçu : une simple visite
        ne doit pas lier le lien à ce visiteur."""
        resp = Client().get(self.url)
        self.assertContains(resp, "Ouvrir mon invitation")
        self.assertNotContains(resp, "Réception")  # rien d'autre avant d'ouvrir
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.device_hash, "")
        self.assertIsNone(self.guest.opened_at)

    def test_open_binds_to_this_phone(self):
        phone = Client()
        resp = open_link(phone, self.guest)
        self.assertRedirects(resp, self.url)
        self.assertIn(DEVICE_COOKIE, resp.cookies)
        cookie = resp.cookies[DEVICE_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.guest.refresh_from_db()
        self.assertTrue(self.guest.device_hash)
        self.assertNotEqual(self.guest.device_hash, cookie.value)  # seule l'empreinte est gardée
        self.assertIsNotNone(self.guest.opened_at)
        page = phone.get(self.url)
        self.assertContains(page, "Koffi Yao")
        self.assertContains(page, "Réception")
        self.assertContains(page, "Envoyer ma réponse")

    def test_forwarded_link_is_refused_on_another_phone(self):
        open_link(Client(), self.guest)
        other = Client()
        resp = other.get(self.url)
        self.assertEqual(resp.status_code, 403)
        self.assertContains(resp, "déjà été ouverte sur un autre téléphone", status_code=403)
        self.assertEqual(open_link(other, self.guest).status_code, 403)
        for url in (
            reverse("events:reply", args=[self.guest.link_token]),
            reverse("events:guest_gallery", args=[self.guest.link_token]),
        ):
            self.assertEqual(other.get(url).status_code, 403, url)
        self.assertEqual(other.get(reverse("events:card_file", args=[self.guest.link_token, "png"])).status_code, 404)

    def test_same_phone_keeps_working_for_several_guests(self):
        """Un même téléphone peut ouvrir les liens de plusieurs invitations
        (la maman qui gère ceux de la famille)."""
        second = Guest.objects.create(event=self.event, name="Adjoua Yao")
        phone = Client()
        open_link(phone, self.guest)
        open_link(phone, second)
        self.assertContains(phone.get(self.url), "Koffi Yao")
        self.assertContains(phone.get(second.get_absolute_url()), "Adjoua Yao")

    def test_reply_then_card(self):
        phone = Client()
        open_link(phone, self.guest)
        resp = phone.post(reverse("events:reply", args=[self.guest.link_token]), {"attending": "oui", "companions": 1})
        self.assertRedirects(resp, self.url)
        self.guest.refresh_from_db()
        self.assertEqual((self.guest.status, self.guest.seats), ("confirme", 2))
        png = phone.get(reverse("events:card_file", args=[self.guest.link_token, "png"]))
        self.assertTrue(png.content.startswith(b"\x89PNG"))
        pdf = phone.get(reverse("events:card_file", args=[self.guest.link_token, "pdf"]))
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertContains(phone.get(self.url), "Modifier ma réponse")

    def test_reply_requires_companions_when_attending(self):
        phone = Client()
        open_link(phone, self.guest)
        url = reverse("events:reply", args=[self.guest.link_token])
        resp = phone.post(url, {"attending": "oui", "companions": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["form"].errors.get("companions"))
        # Qui ne vient pas n'a rien d'autre à indiquer.
        self.assertRedirects(phone.post(url, {"attending": "non", "companions": ""}), self.url)
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.status, "refuse")
        self.assertEqual(phone.get(reverse("events:card_file", args=[self.guest.link_token, "png"])).status_code, 404)

    def test_guest_limit(self):
        self.event.plan.max_guests = 2
        self.event.plan.save()
        other = Guest.objects.create(event=self.event, name="Tonton", status="confirme", companions=1)  # complet
        phone = Client()
        open_link(phone, self.guest)
        resp = phone.post(reverse("events:reply", args=[self.guest.link_token]), {"attending": "oui", "companions": 0})
        self.assertContains(resp, "maximum")
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.status, "attente")
        # Le même invité modifie sa réponse : ses places ne comptent qu'une fois.
        phone2 = Client()
        open_link(phone2, other)
        phone2.post(reverse("events:reply", args=[other.link_token]), {"attending": "oui", "companions": 1})
        other.refresh_from_db()
        self.assertEqual(other.companions, 1)

    def test_organizer_preview_does_not_bind(self):
        self.client.force_login(self.owner)
        resp = self.client.get(self.url)
        self.assertContains(resp, "Aperçu organisateur")
        self.assertEqual(self.client.post(self.url).status_code, 302)
        # Sa « réponse » en aperçu ne change rien.
        self.client.post(reverse("events:reply", args=[self.guest.link_token]), {"attending": "non", "companions": 0})
        self.guest.refresh_from_db()
        self.assertEqual((self.guest.device_hash, self.guest.status), ("", "attente"))
        self.assertContains(self.client.get(reverse("events:public", args=[self.event.slug])), "invité fictif")

    def test_draft_and_archived_events_are_closed(self):
        self.event.status = "brouillon"
        self.event.save()
        self.assertEqual(Client().get(self.url).status_code, 404)
        self.assertEqual(open_link(Client(), self.guest).status_code, 302)
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.device_hash, "")
        self.event.status = "archive"
        self.event.save()
        self.assertEqual(Client().get(self.url).status_code, 404)

    def test_unknown_link(self):
        self.assertEqual(Client().get(reverse("events:invitation", args=["inconnu"])).status_code, 404)

    def test_release_device_and_replace_link(self):
        open_link(Client(), self.guest)
        self.client.force_login(self.owner)
        action = reverse("events:guest_link", args=[self.event.slug, self.guest.pk])
        # Nouveau téléphone : même lien, il s'ouvre sur le prochain téléphone.
        self.client.post(action, {"action": "liberer"})
        new_phone = Client()
        self.assertEqual(open_link(new_phone, self.guest).status_code, 302)
        self.assertContains(new_phone.get(self.url), "Koffi Yao")
        # Lien qui a circulé : remplacé, l'ancien lien et l'ancien QR ne valent plus rien.
        old_token, old_qr = self.guest.link_token, Guest.objects.get(pk=self.guest.pk).qr_token
        self.client.post(action, {"action": "remplacer"})
        self.guest.refresh_from_db()
        self.assertNotEqual(self.guest.link_token, old_token)
        self.assertNotEqual(self.guest.qr_token, old_qr)
        self.assertEqual(self.guest.device_hash, "")
        self.assertEqual(new_phone.get(self.url).status_code, 404)

    def test_release_device_changes_qr_only_with_qr_codes(self):
        self.client.force_login(self.owner)
        action = reverse("events:guest_link", args=[self.event.slug, self.guest.pk])
        for qr_codes in (False, True):
            self.event.plan.qr_codes = qr_codes
            self.event.plan.save()
            before = Guest.objects.get(pk=self.guest.pk).qr_token
            resp = self.client.post(action, {"action": "liberer"}, follow=True)
            after = Guest.objects.get(pk=self.guest.pk).qr_token
            self.assertEqual(before != after, qr_codes)
            if qr_codes:
                self.assertContains(resp, "nouveau QR code")
            else:
                self.assertNotContains(resp, "nouveau QR code")

    def test_link_actions_are_for_managers_only(self):
        controller = make_user("0700000003")
        EventMember.objects.create(event=self.event, user=controller, role="controleur")
        self.client.force_login(controller)
        resp = self.client.post(reverse("events:guest_link", args=[self.event.slug, self.guest.pk]), {"action": "remplacer"})
        self.assertEqual(resp.status_code, 404)

    def test_cover_only_for_team_and_guests_on_their_phone(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.event.cover = SimpleUploadedFile("c.jpg", b"jpeg", content_type="image/jpeg")
        self.event.save()
        url = reverse("events:cover", args=[self.event.slug])
        self.assertEqual(Client().get(url).status_code, 404)
        phone = Client()
        open_link(phone, self.guest)
        self.assertEqual(phone.get(url).status_code, 200)


class OrganizerGuestListTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner)
        self.client.force_login(self.owner)

    def test_whatsapp_button_carries_the_personal_link(self):
        guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250500000010")
        Guest.objects.create(event=self.event, name="Tantie Adjoua")  # sans numéro
        resp = self.client.get(reverse("events:guests", args=[self.event.slug]))
        html = unquote(resp.content.decode())
        self.assertIn("https://wa.me/2250500000010?text=", html)
        self.assertIn("https://wa.me/?text=Bonjour Tantie", html)
        self.assertIn(guest.get_absolute_url(), html)
        self.assertContains(resp, "Pas encore ouvert")
        # Message de rappel au choix.
        resp = self.client.get(reverse("events:guests", args=[self.event.slug]), {"message": "rappel"})
        self.assertIn("rappel", unquote(resp.content.decode()))

    def test_photos_message_only_once_gallery_is_published(self):
        resp = self.client.get(reverse("events:guests", args=[self.event.slug]))
        self.assertNotContains(resp, "Message : Photos")

    def test_guest_without_phone(self):
        url = reverse("events:guest_add", args=[self.event.slug])
        self.client.post(url, {"name": "Tantie Adjoua", "phone": "", "companions": 0, "status": "attente"})
        self.client.post(url, {"name": "Tonton Yao", "phone": "", "companions": 0, "status": "attente"})
        self.assertEqual(Guest.objects.filter(event=self.event, phone="").count(), 2)
        # Un numéro, lui, reste unique dans la liste.
        self.client.post(url, {"name": "Koffi", "phone": "0500000010", "companions": 0, "status": "attente"})
        resp = self.client.post(url, {"name": "Koffi bis", "phone": "0500000010", "companions": 0, "status": "attente"})
        self.assertContains(resp, "déjà dans la liste")

    def test_sms_plans_warn_about_guests_without_phone(self):
        Guest.objects.create(event=self.event, name="Tantie Adjoua")
        self.event.plan.sms_reminders = True
        self.event.plan.save()
        self.assertContains(self.client.get(reverse("events:guests", args=[self.event.slug])), "1 invité(s) sans numéro")
        self.event.plan.sms_reminders = False
        self.event.plan.save()
        self.assertNotContains(self.client.get(reverse("events:guests", args=[self.event.slug])), "sans numéro")

    def test_bulk_import_with_optional_phone(self):
        lines = "Awa Koné, 07 00 00 00 11\nTantie Adjoua\nYao Kouassi,\nKoffi, 07 00 00 00 11"
        self.client.post(reverse("events:guests_bulk", args=[self.event.slug]), {"lines": lines})
        names = sorted(Guest.objects.filter(event=self.event).values_list("name", flat=True))
        self.assertEqual(names, ["Awa Koné", "Tantie Adjoua", "Yao Kouassi"])  # numéro en double refusé

    def test_overview_counts_opened_links(self):
        guest = Guest.objects.create(event=self.event, name="Koffi Yao")
        Guest.objects.create(event=self.event, name="Adjoua")
        open_link(Client(), guest)
        resp = self.client.get(reverse("events:overview", args=[self.event.slug]))
        self.assertContains(resp, "1 carton(s) ouvert(s) sur 2 invité(s)")

    def test_export_has_personal_links(self):
        from io import BytesIO

        from openpyxl import load_workbook

        guest = Guest.objects.create(event=self.event, name="Koffi Yao")
        resp = self.client.get(reverse("events:guests_export", args=[self.event.slug]))
        ws = load_workbook(BytesIO(resp.content)).active
        header = [c.value for c in ws[1]]
        row = [c.value for c in ws[2]]
        self.assertTrue(row[header.index("Lien personnel")].endswith(guest.get_absolute_url()))


@sms_memory
class GuestSmsTests(TestCase):
    """SMS aux invités dans les formules qui en prévoient, avec leur lien."""

    def setUp(self):
        MemoryBackend.outbox.clear()
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner, plan="premium")
        self.reception = self.event.ceremonies.get(name="Réception")
        self.reception.date = timezone.localdate() + timezone.timedelta(days=1)
        self.reception.save()
        self.koffi = Guest.objects.create(event=self.event, name="Koffi", phone="+2250500000010", status="confirme")
        self.tantie = Guest.objects.create(event=self.event, name="Tantie", status="confirme")
        for g in (self.koffi, self.tantie):
            GuestCeremony.objects.create(guest=g, ceremony=self.reception)

    def test_reminder_contains_personal_link_and_skips_guests_without_phone(self):
        self.event.plan.sms_reminders = True
        self.event.plan.save()
        call_command("send_reminders", stdout=StringIO())
        self.assertEqual(len(MemoryBackend.outbox), 1)
        phone, text = MemoryBackend.outbox[0]
        self.assertEqual(phone, "+2250500000010")
        self.assertIn(self.koffi.get_absolute_url(), text)

    def test_gallery_sms_only_in_sms_plans(self):
        self.client.force_login(self.owner)
        self.event.plan.sms_reminders = False
        self.event.plan.save()
        self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"})
        call_command("send_gallery_sms", stdout=StringIO())
        self.assertEqual(MemoryBackend.outbox, [])
        self.event.refresh_from_db()
        self.event.gallery_first_published_at = None
        self.event.gallery_published_at = None
        self.event.save()
        self.event.plan.sms_reminders = True
        self.event.plan.save()
        resp = self.client.post(reverse("gallery:manage", args=[self.event.slug]), {"action": "publish"}, follow=True)
        self.assertContains(resp, "dans les minutes qui viennent")
        self.assertEqual(MemoryBackend.outbox, [])  # rien pendant la requête
        call_command("send_gallery_sms", stdout=StringIO())
        self.assertEqual(len(MemoryBackend.outbox), 1)
        self.assertIn(reverse("events:guest_gallery", args=[self.koffi.link_token]), MemoryBackend.outbox[0][1])
        # Une seule fois, même si la tâche repasse.
        call_command("send_gallery_sms", stdout=StringIO())
        self.assertEqual(len(MemoryBackend.outbox), 1)


class GuestGalleryTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner, plan="premium")
        self.guest = Guest.objects.create(event=self.event, name="Koffi", status="confirme")
        self.url = reverse("events:guest_gallery", args=[self.guest.link_token])

    def test_gallery_through_personal_link(self):
        phone = Client()
        open_link(phone, self.guest)
        self.assertContains(phone.get(self.url), "pas encore en ligne")
        self.event.gallery_published_at = self.event.gallery_first_published_at = timezone.now()
        self.event.save()
        self.assertContains(phone.get(self.url), "Les photos")
        self.assertContains(phone.get(self.guest.get_absolute_url()), "Voir les photos")

    def test_team_gallery_page_needs_an_account(self):
        url = reverse("gallery:view", args=[self.event.slug])
        self.assertEqual(Client().get(url).status_code, 302)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)


@sms_memory
class SharedLinkTests(TestCase):
    """Un seul lien pour tous ; seuls les numéros de la liste ont un carton."""

    def setUp(self):
        from accounts.models import PhoneCode

        MemoryBackend.outbox.clear()
        PhoneCode.objects.all().delete()
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner)  # Essentiel : sans SMS
        self.event.plan.sms_reminders = False
        self.event.plan.save()
        self.guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250500000010")
        self.url = reverse("events:join", args=[self.event.share_token])

    def test_guest_on_the_list_gets_the_card_on_this_phone(self):
        phone = Client()
        self.assertContains(phone.get(self.url), "Entrez votre numéro")
        resp = phone.post(self.url, {"phone": "05 00 00 00 10"})
        self.assertRedirects(resp, self.guest.get_absolute_url())
        self.assertContains(phone.get(self.guest.get_absolute_url()), "Koffi Yao")
        # Revenir par le lien commun ouvre directement son carton.
        self.assertRedirects(phone.get(self.url), self.guest.get_absolute_url())
        self.assertEqual(MemoryBackend.outbox, [])  # pas de SMS dans cette formule

    def test_number_not_on_the_list_gets_nothing(self):
        resp = Client().post(self.url, {"phone": "0500000099"})
        self.assertContains(resp, "pas sur la liste des invités")
        self.assertFalse(Guest.objects.filter(phone="+2250500000099").exists())

    def test_card_taken_on_another_phone(self):
        Client().post(self.url, {"phone": "0500000010"})
        resp = Client().post(self.url, {"phone": "0500000010"})
        self.assertContains(resp, "déjà été ouvert sur un autre téléphone")

    def test_repeated_wrong_numbers_are_blocked(self):
        from events.guest_links import JOIN_FAILURES_PER_HOUR

        phone = Client()
        for i in range(JOIN_FAILURES_PER_HOUR):
            phone.post(self.url, {"phone": f"05000001{i:02d}"})
        resp = phone.post(self.url, {"phone": "0500000010"})  # même un bon numéro
        self.assertContains(resp, "Trop d&#x27;essais")
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.device_hash, "")
        # La limite est propre à l'événement : un autre mariage, même réseau,
        # n'est pas touché.
        other = make_event(self.owner, title="Baptême")
        other.plan.sms_reminders = False
        other.plan.save()
        Guest.objects.create(event=other, name="Ama", phone="+2250500000020")
        resp = phone.post(reverse("events:join", args=[other.share_token]), {"phone": "0500000020"})
        self.assertEqual(resp.status_code, 302)

    def test_sms_plans_confirm_the_number_with_a_code(self):
        from .helpers import last_code

        self.event.plan.sms_reminders = True
        self.event.plan.save()
        phone = Client()
        resp = phone.post(self.url, {"phone": "0500000010"})
        verify = reverse("events:join_verify", args=[self.event.share_token])
        self.assertRedirects(resp, verify)
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.device_hash, "")  # rien avant le code
        code = last_code("+2250500000010")
        bad = "000000" if code != "000000" else "111111"
        self.assertContains(phone.post(verify, {"code": bad}), "incorrect")
        self.assertRedirects(phone.post(verify, {"code": code}), self.guest.get_absolute_url())
        self.assertContains(phone.get(self.guest.get_absolute_url()), "Koffi Yao")

    def test_draft_event_link_is_closed_and_preview_for_organizer(self):
        self.event.status = "brouillon"
        self.event.save()
        self.assertEqual(Client().get(self.url).status_code, 404)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url), "Aperçu organisateur")
        self.client.post(self.url, {"phone": "0500000010"})
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.device_hash, "")

    def test_organizer_shares_and_replaces_the_link(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("events:overview", args=[self.event.slug]))
        self.assertContains(resp, "Partager sur WhatsApp")
        self.assertIn(self.url, unquote(resp.content.decode()))
        self.client.post(reverse("events:share_link_replace", args=[self.event.slug]))
        self.event.refresh_from_db()
        self.assertEqual(Client().get(self.url).status_code, 404)
        self.assertEqual(Client().get(reverse("events:join", args=[self.event.share_token])).status_code, 200)

    def test_share_needs_a_guest_list(self):
        self.guest.delete()
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("events:overview", args=[self.event.slug]))
        self.assertContains(resp, "Ajoutez d'abord votre liste")
        self.assertNotContains(resp, "Partager sur WhatsApp")


@sms_memory
class SmsPlanJoinTests(TestCase):
    """Formules avec SMS : le code récupère le carton, limites propres."""

    def setUp(self):
        from accounts.models import PhoneCode

        MemoryBackend.outbox.clear()
        PhoneCode.objects.all().delete()
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner, plan="premium")
        self.event.plan.sms_reminders = True
        self.event.plan.save()
        self.guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250500000010")
        self.url = reverse("events:join", args=[self.event.share_token])
        self.verify = reverse("events:join_verify", args=[self.event.share_token])

    def _join(self, client, phone="0500000010"):
        from .helpers import last_code

        client.post(self.url, {"phone": phone})
        return client.post(self.verify, {"code": last_code("+2250500000010")})

    def test_code_moves_the_card_to_a_new_browser(self):
        first = Client()
        self._join(first)
        self.assertContains(first.get(self.guest.get_absolute_url()), "Koffi Yao")
        # Même invité, autre navigateur (WhatsApp puis Safari, nouveau téléphone).
        from accounts.models import PhoneCode

        PhoneCode.objects.all().delete()  # délai d'une minute entre deux codes
        second = Client()
        self.assertEqual(second.get(self.guest.get_absolute_url()).status_code, 403)
        self.assertContains(second.get(self.guest.get_absolute_url()), "Récupérer mon carton", status_code=403)
        resp = self._join(second)
        self.assertRedirects(resp, self.guest.get_absolute_url())
        self.assertContains(second.get(self.guest.get_absolute_url()), "Koffi Yao")
        self.assertEqual(first.get(self.guest.get_absolute_url()).status_code, 403)

    def test_without_sms_no_recovery_offered(self):
        self.event.plan.sms_reminders = False
        self.event.plan.save()
        open_link(Client(), self.guest)
        resp = Client().get(self.guest.get_absolute_url())
        self.assertNotContains(resp, "Récupérer mon carton", status_code=403)
        self.assertContains(resp, "demandez à l'organisateur", status_code=403)

    @override_settings(OTP_MAX_PER_IP_HOUR=1, OTP_MAX_PER_IP_DAY=1)
    def test_guest_codes_are_not_limited_by_ip(self):
        from accounts.models import PhoneCode

        others = [Guest.objects.create(event=self.event, name=f"Invité {i}", phone=f"+22505000001{i:02d}") for i in range(3)]
        for g in others:
            Client().post(self.url, {"phone": g.phone})
        self.assertEqual(PhoneCode.objects.filter(purpose=PhoneCode.Purpose.GUEST).count(), 3)

    @override_settings(GUEST_SMS_CODES_DAILY_MAX=1)
    def test_guest_cap_does_not_block_organizer_login(self):
        from accounts.models import PhoneCode

        Client().post(self.url, {"phone": "0500000010"})
        Guest.objects.create(event=self.event, name="Ama", phone="+2250500000011")
        resp = Client().post(self.url, {"phone": "0500000011"})
        self.assertContains(resp, "Trop de codes demandés")
        self.assertEqual(PhoneCode.objects.filter(purpose=PhoneCode.Purpose.GUEST).count(), 1)
        Client().post(reverse("accounts:login"), {"phone": "0700000001"})
        self.assertTrue(PhoneCode.objects.filter(purpose=PhoneCode.Purpose.LOGIN).exists())

    def test_share_button_waits_for_published_invitations(self):
        self.event.status = "brouillon"
        self.event.save()
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("events:overview", args=[self.event.slug]))
        self.assertContains(resp, "Ouvrez d'abord les invitations")
        self.assertNotContains(resp, "Partager sur WhatsApp")


@sms_memory
class GuestCodeSafetyTests(TestCase):
    """Déplacement du carton, codes faux, numéros de l'étranger."""

    def setUp(self):
        from accounts.models import PhoneCode

        MemoryBackend.outbox.clear()
        PhoneCode.objects.all().delete()
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner, plan="premium")
        self.event.plan.sms_reminders = True
        self.event.plan.qr_codes = True
        self.event.plan.save()
        self.guest = Guest.objects.create(event=self.event, name="Koffi Yao", phone="+2250700000001", status="confirme")
        self.url = reverse("events:join", args=[self.event.share_token])
        self.verify = reverse("events:join_verify", args=[self.event.share_token])

    def test_moving_the_card_changes_its_qr_code(self):
        from accounts.models import PhoneCode

        from .helpers import last_code

        intruder = Client()
        open_link(intruder, self.guest)  # lien personnel transféré, ouvert avant lui
        old_qr = Guest.objects.get(pk=self.guest.pk).qr_token
        PhoneCode.objects.all().delete()
        owner_phone = Client()
        owner_phone.post(self.url, {"phone": "0700000001"})
        resp = owner_phone.post(self.verify, {"code": last_code("+2250700000001")}, follow=True)
        self.assertContains(resp, "Son QR code a changé")
        self.guest.refresh_from_db()
        self.assertNotEqual(self.guest.qr_token, old_qr)
        self.assertEqual(intruder.get(self.guest.get_absolute_url()).status_code, 403)

    def test_wrong_guest_codes_never_block_the_organizer_login(self):
        from django.conf import settings

        from accounts.models import PhoneCode

        # Numéro de l'organisatrice, inscrite sur sa propre liste.
        attacker = Client()
        per_code = settings.OTP_MAX_ATTEMPTS
        for _ in range(-(-settings.OTP_MAX_FAILURES_PER_DAY // per_code)):
            PhoneCode.objects.filter(purpose=PhoneCode.Purpose.GUEST).update(created_at=timezone.now() - timezone.timedelta(minutes=2))
            attacker.post(self.url, {"phone": "0700000001"})
            for _ in range(per_code):
                attacker.post(self.verify, {"code": "000000"})
        self.assertTrue(PhoneCode.locked("+2250700000001", PhoneCode.Purpose.GUEST))
        self.assertFalse(PhoneCode.locked("+2250700000001"))
        Client().post(reverse("accounts:login"), {"phone": "0700000001"})
        self.assertTrue(PhoneCode.objects.filter(purpose=PhoneCode.Purpose.LOGIN).exists())

    def test_wrong_codes_count_as_refused_attempts(self):
        from events.guest_links import JOIN_FAILURES_PER_HOUR
        from events.models import JoinFailure

        attacker = Client()
        attacker.post(self.url, {"phone": "0700000001"})
        for _ in range(3):
            attacker.post(self.verify, {"code": "000000"})
        self.assertEqual(JoinFailure.objects.filter(event=self.event).count(), 3)
        for _ in range(JOIN_FAILURES_PER_HOUR - 3):
            JoinFailure.objects.create(event=self.event, ip="127.0.0.1")
        resp = attacker.post(self.verify, {"code": "000000"})
        self.assertContains(resp, "Trop d&#x27;essais")

    def test_foreign_number_hint(self):
        resp = Client().get(self.url)
        self.assertContains(resp, "Numéro de l&#x27;étranger")
        # Numéro français sans indicatif : refusé, avec la façon de l'écrire.
        resp = Client().post(self.url, {"phone": "0612345678"})
        self.assertContains(resp, "commencez par + et l&#x27;indicatif du pays")
        # Numéro ivoirien valable mais absent de la liste : même rappel.
        resp = Client().post(self.url, {"phone": "0500000099"})
        self.assertContains(resp, "pas sur la liste")
        self.assertContains(resp, "commencez par + et l&#x27;indicatif du pays")
        Guest.objects.create(event=self.event, name="Ama", phone="+33612345678")
        resp = Client().post(self.url, {"phone": "+33 6 12 34 56 78"})
        self.assertEqual(resp.status_code, 302)



class RepliesClosedTests(TestCase):
    """Le jour de la première cérémonie, les invités ne changent plus leur
    réponse ; l'organisateur, si."""

    def setUp(self):
        self.owner = make_user("0700000001", "Awa")
        self.event = make_event(self.owner)
        self.guest = Guest.objects.create(event=self.event, name="Koffi", status="confirme")
        self.phone = Client()
        open_link(self.phone, self.guest)
        self.reply = reverse("events:reply", args=[self.guest.link_token])

    def set_first_date(self, days):
        self.event.ceremonies.update(date=timezone.localdate() + timezone.timedelta(days=days + 1))
        first = self.event.ceremonies.first()
        first.date = timezone.localdate() + timezone.timedelta(days=days)
        first.save()

    def test_replies_open_before_the_day(self):
        self.set_first_date(1)
        self.assertContains(self.phone.get(self.guest.get_absolute_url()), "Modifier ma réponse")
        self.phone.post(self.reply, {"attending": "non"})
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.status, "refuse")

    def test_replies_closed_on_the_day_and_after(self):
        for days in (0, -3):
            self.set_first_date(days)
            page = self.phone.get(self.guest.get_absolute_url())
            self.assertNotContains(page, "Modifier ma réponse")
            resp = self.phone.post(self.reply, {"attending": "non"}, follow=True)
            self.assertContains(resp, "Les réponses sont closes")
            self.guest.refresh_from_db()
            self.assertEqual(self.guest.status, "confirme")

    def test_pending_guest_told_to_contact_organizers(self):
        self.set_first_date(0)
        Guest.objects.filter(pk=self.guest.pk).update(status="attente")
        page = self.phone.get(self.guest.get_absolute_url())
        self.assertContains(page, "contactez les organisateurs")
        self.assertNotContains(page, "Envoyer ma réponse")

    def test_undated_event_stays_open(self):
        self.event.ceremonies.update(date=None)
        self.assertFalse(self.event.replies_closed)
