"""Chaque fonctionnalité n'apparaît, et ne fonctionne, que si la formule
payée de l'événement l'inclut."""

import json

from django.test import TestCase, override_settings
from django.urls import reverse

from events.models import EventMember, MemberInvite, Payment, Plan

from .helpers import make_event, make_user

TAB_GALLERY = ">Galerie</a>"
TAB_SCAN = ">Scan</a>"


class PlanFeaturesTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.client.force_login(self.owner)

    def page(self, event, name):
        return self.client.get(reverse(f"events:{name}", args=[event.slug]))

    def test_tabs_follow_the_plan(self):
        expected = {  # formule -> (galerie, scan)
            "decouverte": (False, False),
            "essentiel": (False, True),
            "premium": (True, True),
            "prestige": (True, True),
        }
        for i, (code, (gallery, scan)) in enumerate(expected.items()):
            with self.subTest(code):
                event = make_event(self.owner, plan=code, title=f"Événement {i}")
                html = self.page(event, "overview").content.decode()
                self.assertEqual(TAB_GALLERY in html, gallery)
                self.assertEqual(TAB_SCAN in html, scan)
                self.assertEqual("<th>Arrivés</th>" in html, scan)

    def test_scan_api_closed_without_qr_codes(self):
        event = make_event(self.owner, plan="decouverte")
        self.assertContains(self.page(event, "scan"), "", status_code=200)  # page explicative
        for name in ("scan_data", "scan_sw"):
            self.assertEqual(self.page(event, name).status_code, 404, name)
        for name in ("scan_check", "scan_sync"):
            resp = self.client.post(
                reverse(f"events:{name}", args=[event.slug]), json.dumps({}), content_type="application/json"
            )
            self.assertEqual(resp.status_code, 404, name)

    def test_team_roles_follow_the_plan(self):
        def roles(code, title):
            event = make_event(self.owner, plan=code, title=title)
            form = self.page(event, "members").context["form"]
            return event, [value for value, _ in form.fields["role"].choices]

        event, choices = roles("decouverte", "A")
        self.assertEqual(choices, ["coorganisateur"])
        self.assertEqual(roles("essentiel", "B")[1], ["coorganisateur", "controleur"])
        self.assertEqual(roles("premium", "C")[1], ["coorganisateur", "photographe", "controleur"])
        # Un rôle hors formule envoyé à la main est refusé.
        self.client.post(reverse("events:members", args=[event.slug]), {"role": "photographe"})
        self.assertFalse(MemberInvite.objects.filter(event=event).exists())

    def test_invite_for_role_outside_plan_cannot_be_accepted(self):
        event = make_event(self.owner, plan="decouverte")
        invite = MemberInvite.objects.create(event=event, role="controleur", created_by=self.owner)
        guest = make_user("0500000010", "Koffi Yao")
        self.client.force_login(guest)
        self.client.post(reverse("events:accept_invite", args=[invite.token]))
        self.assertFalse(EventMember.objects.filter(event=event, user=guest).exists())

    def test_settings_show_only_included_options(self):
        cases = {"decouverte": (False, False), "premium": (False, True), "prestige": (True, True)}
        for i, (code, (slug, gallery)) in enumerate(cases.items()):
            with self.subTest(code):
                event = make_event(self.owner, plan=code, title=f"Réglages {i}")
                fields = self.page(event, "settings").context["form"].fields
                self.assertEqual("slug" in fields, slug)
                self.assertEqual("gallery_enabled" in fields, gallery)

    def test_free_plan_cannot_change_address_by_hand(self):
        event = make_event(self.owner, plan="decouverte")
        form = self.page(event, "settings").context["form"]
        data = {k: v for k, v in form.initial.items() if v not in (None, "") and k in form.fields and k != "cover"}
        data.update({"slug": "pirate", "card_template": ""})
        resp = self.client.post(reverse("events:settings", args=[event.slug]), data)
        self.assertRedirects(resp, reverse("events:settings", args=[event.slug]))  # le reste est enregistré
        event.refresh_from_db()
        self.assertNotEqual(event.slug, "pirate")

    def test_card_placement_without_qr_codes(self):
        event = make_event(self.owner, plan="decouverte")
        resp = self.page(event, "card_design")
        self.assertNotIn("qr_size", resp.context["placement_form"].fields)
        self.assertNotContains(resp, "QR code personnel")

    def test_late_payment_for_lower_plan_does_not_downgrade(self):
        event = make_event(self.owner, plan="decouverte")
        essentiel, premium = Plan.objects.get(code="essentiel"), Plan.objects.get(code="premium")
        # Ancien paiement remplacé (annulé par le parcours de paiement), mais
        # réglé quand même chez l'agrégateur après le nouveau.
        cheap = Payment.objects.create(
            event=event, plan=essentiel, payer=self.owner, amount=15000, status=Payment.Status.CANCELLED
        )
        rich = Payment.objects.create(event=event, plan=premium, payer=self.owner, amount=35000)
        rich.mark_paid()
        with self.assertLogs("mesmogos", "ERROR"):
            cheap.mark_paid()  # payé en trop : à rembourser
        event.refresh_from_db()
        cheap.refresh_from_db()
        self.assertEqual(event.plan, premium)
        self.assertEqual(cheap.refund_amount, 15000)

    def test_unpaid_upgrade_unlocks_nothing(self):
        event = make_event(self.owner, plan="decouverte")
        Payment.objects.create(event=event, plan=Plan.objects.get(code="premium"), payer=self.owner, amount=35000)
        html = self.page(event, "overview").content.decode()
        self.assertNotIn(TAB_GALLERY, html)
        self.assertNotIn(TAB_SCAN, html)


@override_settings(SMS_BACKEND="memory")
class OldAddressTests(TestCase):
    """Changer l'adresse d'un événement ne casse pas les liens déjà envoyés."""

    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="prestige", title="Mariage Awa")
        self.client.force_login(self.owner)

    def rename(self, event, slug):
        url = reverse("events:settings", args=[event.slug])
        form = self.client.get(url).context["form"]
        data = {k: v for k, v in form.initial.items() if v not in (None, "") and k in form.fields and k != "cover"}
        data.update({"slug": slug, "card_template": ""})
        return self.client.post(url, data)

    def test_old_address_redirects_to_the_new_one(self):
        old = self.event.slug
        self.rename(self.event, "awa-et-yao")
        self.event.refresh_from_db()
        self.assertEqual(self.event.slug, "awa-et-yao")
        self.assertRedirects(self.client.get(f"/{old}/?source=sms"), "/awa-et-yao/?source=sms")
        self.assertRedirects(
            self.client.get(f"/{old}/mon-carton/"), "/awa-et-yao/mon-carton/", fetch_redirect_response=False
        )
        self.assertRedirects(self.client.get(f"/tableau/{old}/invites/"), "/tableau/awa-et-yao/invites/")
        self.assertEqual(self.client.get("/inconnue/").status_code, 404)

    def test_old_address_cannot_be_taken_by_another_event(self):
        old = self.event.slug
        self.rename(self.event, "awa-et-yao")
        other = make_event(self.owner, plan="prestige", title="Mariage Awa")  # même titre
        self.assertNotEqual(other.slug, old)
        resp = self.rename(other, old)
        self.assertContains(resp, "Cette adresse est déjà prise.")

    def test_going_back_to_an_old_address(self):
        from events.models import EventSlugAlias

        old = self.event.slug
        self.rename(self.event, "awa-et-yao")
        self.event.refresh_from_db()
        self.rename(self.event, old)
        self.event.refresh_from_db()
        self.assertEqual(self.event.slug, old)
        self.assertEqual(list(EventSlugAlias.objects.values_list("slug", flat=True)), ["awa-et-yao"])
        self.assertRedirects(self.client.get("/awa-et-yao/"), f"/{old}/")


@override_settings(SMS_BACKEND="memory")
class EventSettingsLimitsTests(TestCase):
    def setUp(self):
        import tempfile

        self.media = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.media, True)
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="premium")
        self.client.force_login(self.owner)
        self.url = reverse("events:settings", args=[self.event.slug])

    def data(self, **extra):
        form = self.client.get(self.url).context["form"]
        data = {k: v for k, v in form.initial.items() if v not in (None, "") and k in form.fields and k != "cover"}
        data.update({"card_template": ""}, **extra)
        return data

    def photo(self, size, fmt="JPEG", name="photo.jpg"):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", size, (200, 120, 50)).save(buf, fmt)
        return SimpleUploadedFile(name, buf.getvalue())

    def test_cover_is_reduced(self):
        from PIL import Image

        with self.settings(MEDIA_ROOT=self.media):
            resp = self.client.post(self.url, self.data(cover=self.photo((4000, 3000))))
            self.assertEqual(resp.status_code, 302)
            self.event.refresh_from_db()
            with Image.open(self.event.cover.path) as img:
                self.assertEqual((img.format, img.size), ("JPEG", (1600, 1200)))

    def test_huge_cover_is_refused(self):
        with self.settings(MEDIA_ROOT=self.media):
            resp = self.client.post(self.url, self.data(cover=self.photo((8000, 6000), "PNG", "a.png")))
        self.assertContains(resp, "40 mégapixels au maximum")

    def test_companions_are_capped(self):
        resp = self.client.post(self.url, self.data(max_companions=500))
        self.assertContains(resp, "inférieure ou égale à 10")
        self.assertEqual(self.client.post(self.url, self.data(max_companions=10)).status_code, 302)
