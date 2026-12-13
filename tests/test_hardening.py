"""Export Excel sans formules, liens d'équipe limités dans le temps,
alertes par e-mail, pages d'erreur en français, admin protégée."""

import io
import logging
from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import LoginFailure, User
from events.models import EventMember, Guest, MemberInvite

from .helpers import make_event, make_user


class ExcelExportTests(TestCase):
    def test_guest_text_never_becomes_a_formula(self):
        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner)
        evil = '=HYPERLINK("https://exemple.invalid","Cliquez")'
        Guest.objects.create(event=event, name=evil, phone="+2250500000010", menu="+1+1", status="confirme")
        self.client.force_login(owner)
        resp = self.client.get(reverse("events:guests_export", args=[event.slug]))
        ws = load_workbook(io.BytesIO(resp.content)).active
        row = [c for c in ws[2]]
        self.assertEqual((row[0].value, row[0].data_type), (evil, "s"))
        self.assertEqual(row[5].data_type, "s")


class TeamInviteTests(TestCase):
    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner)
        self.friend = make_user("0500000010", "Koffi Yao")

    def accept(self, invite):
        self.client.force_login(self.friend)
        return self.client.post(reverse("events:accept_invite", args=[invite.token]))

    def test_link_expires_after_seven_days(self):
        invite = MemberInvite.objects.create(event=self.event, role="coorganisateur", created_by=self.owner)
        MemberInvite.objects.filter(pk=invite.pk).update(created_at=timezone.now() - timedelta(days=8))
        self.accept(invite)
        self.assertFalse(EventMember.objects.filter(user=self.friend).exists())
        # Plus affiché dans la page Équipe.
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("events:members", args=[self.event.slug])).context["invites"], [])

    def test_fresh_link_works(self):
        invite = MemberInvite.objects.create(event=self.event, role="coorganisateur", created_by=self.owner)
        self.accept(invite)
        self.assertTrue(EventMember.objects.filter(user=self.friend, role="coorganisateur").exists())

    def test_organizer_can_revoke_a_link(self):
        invite = MemberInvite.objects.create(event=self.event, role="coorganisateur", created_by=self.owner)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("events:members", args=[self.event.slug]))
        self.assertContains(page, "Annuler ce lien")
        self.client.post(reverse("events:members", args=[self.event.slug]), {"revoke": invite.pk})
        self.assertFalse(MemberInvite.objects.filter(pk=invite.pk).exists())
        self.client.force_login(self.friend)
        self.assertEqual(self.client.get(reverse("events:accept_invite", args=[invite.token])).status_code, 404)

    def test_cannot_revoke_another_events_link(self):
        other = make_event(make_user("0700000002", "Autre Orga"), title="Autre fête")
        invite = MemberInvite.objects.create(event=other, role="coorganisateur", created_by=other.owner)
        self.client.force_login(self.owner)
        self.client.post(reverse("events:members", args=[self.event.slug]), {"revoke": invite.pk})
        self.assertTrue(MemberInvite.objects.filter(pk=invite.pk).exists())


class AlertEmailTests(TestCase):
    @override_settings(DEBUG=False, ADMINS=["alertes@exemple.ci"])
    def test_app_errors_are_emailed_to_admins(self):
        logging.getLogger("mesmogos").error("Paiement en double abc : 15000 FCFA à rembourser")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alertes@exemple.ci"])
        self.assertIn("Paiement en double", mail.outbox[0].subject)

    def test_missing_admins_is_reported_by_deploy_check(self):
        from accounts.checks import production_settings

        with self.settings(ADMINS=[]):
            self.assertIn("mesmogos.W006", {w.id for w in production_settings(None)})


@override_settings(DEBUG=False)
class ErrorPageTests(TestCase):
    def test_404_is_in_french(self):
        resp = self.client.get("/compte/cette-page-n-existe-pas/")
        self.assertEqual(resp.status_code, 404)
        self.assertContains(resp, "Page introuvable", status_code=404)
        self.assertContains(resp, "Retour à l'accueil", status_code=404)

    def test_500_page_renders_without_context(self):
        from django.template.loader import get_template

        html = get_template("500.html").render({})
        self.assertIn("Erreur momentanée", html)


class AdminLoginGuardTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("0700000099", "Admin", is_staff=True, is_superuser=True)
        self.staff.set_password("mot-de-passe-de-test-long")
        self.staff.save()
        self.url = reverse("admin:login")

    def login(self, password, ip="203.0.113.7"):
        return self.client.post(
            self.url, {"username": self.staff.phone, "password": password}, REMOTE_ADDR=ip
        )

    def test_blocked_after_five_failures_even_with_right_password(self):
        for _ in range(5):
            self.assertEqual(self.login("mauvais").status_code, 200)
        self.assertEqual(LoginFailure.objects.count(), 5)
        resp = self.login("mot-de-passe-de-test-long")
        self.assertEqual(resp.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_account_protected_from_many_addresses(self):
        for i in range(10):
            self.login("mauvais", ip=f"198.51.100.{i}")
        self.assertEqual(self.login("mot-de-passe-de-test-long", ip="192.0.2.1").status_code, 429)

    def test_window_expires(self):
        for _ in range(5):
            self.login("mauvais")
        LoginFailure.objects.update(created_at=timezone.now() - timedelta(minutes=16))
        resp = self.login("mot-de-passe-de-test-long")
        self.assertEqual(resp.status_code, 302)


class InputLengthTests(TestCase):
    """Des saisies trop longues : refusées proprement, pas d'erreur 500 sous
    PostgreSQL (SQLite, utilisé en local, ne vérifie pas les longueurs)."""

    def setUp(self):
        self.owner = make_user("0700000001", "Awa Koné")
        self.client.force_login(self.owner)

    def test_bulk_import_skips_too_long_names(self):
        event = make_event(self.owner)
        lines = f"{'A' * 151}, 0500000010\nKoffi Yao, 0500000011"
        resp = self.client.post(reverse("events:guests_bulk", args=[event.slug]), {"lines": lines}, follow=True)
        self.assertContains(resp, "Ligne 1 : nom trop long")
        self.assertEqual(list(event.guests.values_list("name", flat=True)), ["Koffi Yao"])

    def test_album_title_too_long_is_refused(self):
        event = make_event(self.owner, plan="premium")
        url = reverse("gallery:upload", args=[event.slug])
        self.client.get(url)
        before = event.albums.count()
        resp = self.client.post(url, {"title": "x" * 101}, follow=True)
        self.assertContains(resp, "Titre trop long")
        self.assertEqual(event.albums.count(), before)


class LegalPageTests(TestCase):
    def test_describes_what_the_app_does(self):
        resp = self.client.get(reverse("legal"))
        for text in ["appareil de confiance", "7 jours", "supprimer définitivement", "effacée", "supprimer votre compte"]:
            self.assertContains(resp, text)
        self.assertNotContains(resp, "mailto:")
        with self.settings(CONTACT_EMAIL="donnees@exemple.ci"):
            self.assertContains(self.client.get(reverse("legal")), "mailto:donnees@exemple.ci")


class ColumnLengthTests(TestCase):
    """SQLite (tests locaux) ne vérifie pas les longueurs : une valeur par
    défaut trop longue ne casse que sous PostgreSQL, en production."""

    def test_generated_defaults_fit_their_column(self):
        from django.apps import apps
        from django.db import models

        checked = 0
        for model in apps.get_models():
            for field in model._meta.concrete_fields:
                if isinstance(field, models.CharField) and field.max_length and field.has_default() and callable(field.default):
                    for _ in range(20):  # certaines générations varient en longueur
                        value = field.default()
                        self.assertLessEqual(len(value), field.max_length, f"{model.__name__}.{field.name} : {value!r}")
                    checked += 1
        self.assertGreaterEqual(checked, 3)
