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

from .helpers import make_event, make_user, open_link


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


class SmsAlphabetTests(TestCase):
    """Un caractère hors de l'alphabet standard fait passer le SMS à 70
    caractères au lieu de 160 : souvent 2 SMS facturés au lieu d'1."""

    def test_message_is_converted_before_sending(self):
        from accounts.sms import GSM_CHARS, MemoryBackend, send_sms

        MemoryBackend.outbox.clear()
        with self.settings(SMS_BACKEND="memory"):
            send_sms("+2250700000001", "Mes Môgôs : Fête de Baptême — Fiançailles d’Awa, été à où")
        sent = MemoryBackend.outbox[-1][1]
        self.assertEqual(sent, "Mes Mogos : Fete de Bapteme - Fiancailles d'Awa, été à où")
        self.assertTrue(all(c in GSM_CHARS for c in sent))

    def test_text_without_equivalent_is_kept_readable(self):
        from accounts.sms import to_gsm

        self.assertEqual(to_gsm("Fête 🎉"), "Fête 🎉")


class IvorianPhoneTests(TestCase):
    """Un numéro qui ne peut pas recevoir de SMS est refusé dès la saisie :
    sinon l'invité attend un code qui n'arrive jamais."""

    def test_rules(self):
        from django.core.exceptions import ValidationError

        from accounts.phone import normalize_phone

        self.assertEqual(normalize_phone("07 08 09 10 11"), "+2250708091011")
        self.assertEqual(normalize_phone("00225 05 00 00 00 10"), "+2250500000010")
        self.assertEqual(normalize_phone("+33 6 12 34 56 78"), "+33612345678")  # diaspora
        for bad in ["+225 07 07 07 07 0", "27 12 34 56 78", "12 34 56 78 90", "+225 07070707070"]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                normalize_phone(bad)

    def test_login_form_explains(self):
        resp = self.client.post(reverse("accounts:login"), {"phone": "27 22 44 55 66"})
        self.assertContains(resp, "numéro de mobile")


class ContentSecurityPolicyTests(TestCase):
    def test_pages_have_a_policy_and_inline_scripts_carry_the_nonce(self):
        import re

        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner)
        type(event).objects.filter(pk=event.pk).update(status=type(event).Status.PUBLISHED)
        ceremony = event.ceremonies.first()
        type(ceremony).objects.filter(pk=ceremony.pk).update(date=timezone.localdate() + timedelta(days=10))
        guest = Guest.objects.create(event=event, name="Koffi Yao")
        open_link(self.client, guest)
        resp = self.client.get(guest.get_absolute_url())  # page de l'invité, avec son compte à rebours
        policy = resp["Content-Security-Policy"]
        self.assertIn("script-src 'self' 'nonce-", policy)
        self.assertNotIn("unsafe-inline' https", policy.split("script-src")[1].split(";")[0])
        nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
        scripts = re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", resp.content.decode())
        self.assertTrue(scripts)
        for attrs in scripts:
            self.assertIn(f'nonce="{nonce}"', attrs)

    def test_no_inline_event_handlers_in_templates(self):
        import pathlib
        import re

        from django.conf import settings

        offenders = [
            str(p) for p in pathlib.Path(settings.BASE_DIR, "templates").rglob("*.html")
            if re.search(r"\son[a-z]+=\"", p.read_text(encoding="utf-8"))
        ]
        self.assertEqual(offenders, [])

    def test_media_keep_their_own_policy(self):
        from gallery.views import MEDIA_CSP

        self.assertIn("sandbox", MEDIA_CSP)


class QueryCountTests(TestCase):
    def test_dashboard_queries_do_not_grow_with_events(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        owner = make_user("0700000001", "Awa Koné")
        self.client.force_login(owner)

        def count():
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get(reverse("events:dashboard")).status_code, 200)
            return len(q)

        make_event(owner, title="Fête 1")
        few = count()
        for i in range(2, 9):
            make_event(owner, title=f"Fête {i}")
        self.assertEqual(count(), few)

    def test_album_counts_in_one_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from gallery.models import Album

        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner, plan="premium")
        self.client.force_login(owner)
        url = reverse("gallery:upload", args=[event.slug])
        self.client.get(url)  # crée les albums par cérémonie
        with CaptureQueriesContext(connection) as q:
            self.client.get(url)
        few = len(q)
        for i in range(5):
            Album.objects.create(event=event, title=f"Album {i}")
        with CaptureQueriesContext(connection) as q:
            self.client.get(url)
        self.assertEqual(len(q), few)


class DatabaseRulesTests(TestCase):
    def test_one_pending_payment_per_event_is_enforced_by_the_database(self):
        from django.db import IntegrityError, transaction

        from events.models import Payment, Plan

        owner = make_user("0700000001", "Awa Koné")
        event = make_event(owner)
        plan = Plan.objects.get(code="premium")
        Payment.objects.create(event=event, plan=plan, payer=owner, amount=1000)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(event=event, plan=plan, payer=owner, amount=1000)
        # Un paiement annulé ou payé ne compte pas.
        Payment.objects.filter(event=event).update(status=Payment.Status.CANCELLED)
        Payment.objects.create(event=event, plan=plan, payer=owner, amount=1000)

    def test_postgres_connection_settings(self):
        """Réglages lus quand POSTGRES_DB est défini (production, workflow)."""
        import importlib
        import os
        from unittest.mock import patch

        import config.settings as settings_module

        with patch.dict(os.environ, {"POSTGRES_DB": "x", "DJANGO_DEBUG": "1"}):
            reloaded = importlib.reload(settings_module)
            db = reloaded.DATABASES["default"]
        importlib.reload(settings_module)
        self.assertEqual(db["CONN_MAX_AGE"], 60)
        self.assertTrue(db["CONN_HEALTH_CHECKS"])
        self.assertEqual(db["OPTIONS"]["options"], "-c statement_timeout=30000")


class ReservedSlugTests(TestCase):
    def test_every_fixed_site_address_is_reserved(self):
        """Un événement ne doit jamais recevoir l'adresse d'une page du site
        (ex. « Hors ligne » -> /hors-ligne/, la page hors connexion)."""
        from django.urls import get_resolver, resolve
        from django.utils.text import slugify

        from events.models import RESERVED_SLUGS, Event

        firsts = set()
        for pattern in get_resolver().url_patterns:
            route = str(pattern.pattern)
            sub = getattr(pattern, "url_patterns", None)
            routes = [route + str(p.pattern) for p in sub] if sub is not None and route == "" else [route]
            for r in routes:
                first = r.split("/")[0]
                if first and "<" not in first:
                    firsts.add(first)
        for first in firsts:
            slug = slugify(first)
            if slug and resolve(f"/{slug}/").view_name != "events:public":
                self.assertIn(slug, RESERVED_SLUGS, f"/{slug}/ est une page du site : adresse à réserver")
        self.assertEqual(Event.unique_slug("Hors ligne"), "hors-ligne-evenement")


class ErrorReportTests(TestCase):
    def test_codes_and_numbers_are_masked_in_error_reports(self):
        """L'e-mail envoyé aux administrateurs sur une erreur 500 ne contient
        ni le code de connexion ni le numéro saisis."""
        import sys

        from django.test import RequestFactory
        from django.views.debug import ExceptionReporter

        request = RequestFactory().post(
            "/compte/connexion/code/", {"code": "482913", "phone": "0700000001", "attending": "oui"}
        )
        try:
            raise RuntimeError("panne")
        except RuntimeError:
            exc_info = sys.exc_info()
        with self.settings(DEBUG=False):
            text = ExceptionReporter(request, *exc_info).get_traceback_text()
        self.assertNotIn("482913", text)
        self.assertNotIn("0700000001", text)
        self.assertIn("oui", text)  # le reste du formulaire reste lisible
