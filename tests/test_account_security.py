"""Sessions, appareils de confiance, alertes de configuration, suppression
du compte et comptes inactifs."""

import re
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import devices
from accounts.models import User
from accounts.sms import MemoryBackend
from events.models import EventMember, Guest

from .helpers import last_code, make_event, make_user, sms_memory


def email_code():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


def sms_login(client, phone):
    client.post(reverse("accounts:login"), {"phone": phone})
    return client.post(reverse("accounts:verify"), {"code": last_code("+225" + phone.replace(" ", "")[-10:])})


def is_authenticated(client):
    resp = client.get(reverse("accounts:phone_change"))
    return resp.status_code == 200


@sms_memory
class SessionTests(TestCase):
    def setUp(self):
        MemoryBackend.outbox.clear()
        mail.outbox.clear()
        self.user = make_user("0700000001", "Awa Koné")

    def test_existing_sessions_survive_deploy(self):
        """session_version = 0 : même empreinte que Django, personne n'est
        déconnecté à la mise en production."""
        from django.contrib.auth.base_user import AbstractBaseUser

        self.assertEqual(self.user.get_session_auth_hash(), AbstractBaseUser.get_session_auth_hash(self.user))

    def test_recovery_logs_out_the_thief(self):
        self.user.email, self.user.email_verified_at = "awa@example.com", timezone.now()
        self.user.save()
        thief = Client()
        thief.force_login(self.user)
        self.assertTrue(is_authenticated(thief))
        owner = Client()
        owner.post(reverse("accounts:recovery"), {"phone": "0700000001"})
        owner.post(reverse("accounts:recovery_code"), {"code": email_code()})
        owner.post(reverse("accounts:recovery_phone"), {"phone": "0500000050"})
        owner.post(reverse("accounts:recovery_confirm"), {"code": last_code("+2250500000050")})
        self.assertTrue(is_authenticated(owner))
        self.assertFalse(is_authenticated(thief))

    def test_phone_change_keeps_this_device_and_ends_others(self):
        other = Client()
        other.force_login(self.user)
        self.client.force_login(self.user)
        self.client.post(reverse("accounts:phone_change"), {"phone": "0700000001"})
        self.client.post(reverse("accounts:phone_change"), {"phone": "0500000050"})
        self.client.post(reverse("accounts:phone_change_verify"), {"code": last_code("+2250500000050")})
        self.assertTrue(is_authenticated(self.client))
        self.assertFalse(is_authenticated(other))

    def test_logout_everywhere(self):
        other = Client()
        other.force_login(self.user)
        self.client.force_login(self.user)
        self.client.post(reverse("accounts:logout_everywhere"))
        self.assertTrue(is_authenticated(self.client))
        self.assertFalse(is_authenticated(other))


@sms_memory
class TrustedDeviceTests(TestCase):
    def setUp(self):
        MemoryBackend.outbox.clear()
        mail.outbox.clear()
        self.user = User.objects.create_user(
            "0700000001", "Awa Koné", email="awa@example.com", email_verified_at=timezone.now()
        )

    def test_new_device_needs_email_code(self):
        resp = sms_login(self.client, "0700000001")
        self.assertRedirects(resp, reverse("accounts:device"))
        self.assertFalse(is_authenticated(self.client))  # le code SMS seul ne suffit pas
        self.assertEqual(mail.outbox[-1].to, ["awa@example.com"])
        page = self.client.get(reverse("accounts:device"))
        self.assertContains(page, "a•••@example.com")
        resp = self.client.post(reverse("accounts:device"), {"code": email_code()})
        self.assertRedirects(resp, reverse("events:dashboard"), fetch_redirect_response=False)
        self.assertIn(devices.COOKIE, resp.cookies)
        self.assertTrue(is_authenticated(self.client))
        # Même appareil, plus tard : plus de code e-mail.
        self.client.post(reverse("accounts:logout"))
        resp = sms_login(self.client, "0700000001")
        self.assertRedirects(resp, reverse("events:dashboard"), fetch_redirect_response=False)

    def test_recycled_sim_alone_is_not_enough(self):
        """Le nouveau titulaire de la puce reçoit le SMS mais pas l'e-mail."""
        stranger = Client()
        sms_login(stranger, "0700000001")
        bad = "000000" if email_code() != "000000" else "111111"
        resp = stranger.post(reverse("accounts:device"), {"code": bad})
        self.assertContains(resp, "Code incorrect ou expiré.")
        self.assertFalse(is_authenticated(stranger))

    def test_account_without_confirmed_email_is_not_asked(self):
        make_user("0700000002", "Yao Kouassi")
        resp = sms_login(self.client, "0700000002")
        self.assertRedirects(resp, reverse("events:dashboard"), fetch_redirect_response=False)

    def test_trusted_devices_forgotten_after_ending_sessions(self):
        sms_login(self.client, "0700000001")
        self.client.post(reverse("accounts:device"), {"code": email_code()})
        self.client.post(reverse("accounts:logout"))
        self.user.end_other_sessions()
        self.assertRedirects(sms_login(self.client, "0700000001"), reverse("accounts:device"))

    def test_forged_cookie_is_ignored(self):
        self.client.cookies[devices.COOKIE] = f"{self.user.pk}:x"
        self.assertRedirects(sms_login(self.client, "0700000001"), reverse("accounts:device"))


class DeployCheckTests(TestCase):
    def test_development_settings_are_reported(self):
        from accounts.checks import production_settings

        ids = {w.id for w in production_settings(None)}
        self.assertTrue({"mesmogos.W001", "mesmogos.W002", "mesmogos.W003", "mesmogos.W004"} <= ids)

    @override_settings(
        SMS_BACKEND="fournisseur", EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        PAYMENT_BACKEND="cinetpay", TRUSTED_PROXY_COUNT=1, SECRET_KEY="x" * 50, ADMINS=["alertes@exemple.ci"],
    )
    def test_production_settings_are_clean(self):
        from accounts.checks import production_settings

        self.assertEqual(production_settings(None), [])

    @override_settings(DEBUG=True)
    def test_debug_and_dev_secret_key_stop_the_deploy(self):
        from django.core.checks import ERROR

        from accounts.checks import production_settings

        errors = {w.id for w in production_settings(None) if w.level >= ERROR}
        self.assertEqual(errors, {"mesmogos.E001", "mesmogos.E002"})


@sms_memory
class DeleteAccountTests(TestCase):
    def setUp(self):
        self.organizer = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.organizer)
        self.guest_user = make_user("0500000010", "Koffi Yao")
        EventMember.objects.create(event=self.event, user=self.guest_user, role="photographe")

    def test_team_member_deletes_account(self):
        self.client.force_login(self.guest_user)
        url = reverse("accounts:delete")
        resp = self.client.post(url, {"phone": "0500000099", "confirm": "on"})
        self.assertContains(resp, "ne correspond pas")
        resp = self.client.post(url, {"phone": "0500000010", "confirm": "on"})
        self.assertRedirects(resp, reverse("home"))
        self.guest_user.refresh_from_db()
        self.assertEqual((self.guest_user.name, self.guest_user.is_active), ("", False))
        self.assertTrue(self.guest_user.phone.startswith("supprime-"))
        self.assertFalse(EventMember.objects.filter(user=self.guest_user).exists())
        self.assertNotIn("_auth_user_id", self.client.session)
        # Le numéro est libre : une nouvelle connexion crée un compte neuf.
        sms_login(self.client, "0500000010")
        self.assertNotEqual(self.client.session["_auth_user_id"], str(self.guest_user.pk))

    def test_organizer_with_current_event_is_blocked(self):
        self.client.force_login(self.organizer)
        resp = self.client.post(reverse("accounts:delete"), {"phone": "0700000001", "confirm": "on"})
        self.assertContains(resp, "Vous organisez encore 1 événement")
        self.organizer.refresh_from_db()
        self.assertTrue(self.organizer.is_active)


class InactiveAccountTests(TestCase):
    def test_purge_inactive_accounts_only_when_enabled(self):
        old = make_user("0500000020", "Ancien Invité")
        User.objects.filter(pk=old.pk).update(last_login=timezone.now() - timedelta(days=800))
        organizer = make_user("0700000001", "Awa Koné")
        User.objects.filter(pk=organizer.pk).update(last_login=timezone.now() - timedelta(days=800))
        make_event(organizer)  # événement en cours : compte gardé
        call_command("purge_expired", stdout=StringIO())
        old.refresh_from_db()
        self.assertTrue(old.is_active)  # désactivé par défaut (0)
        with self.settings(ACCOUNT_INACTIVE_MONTHS=24):
            call_command("purge_expired", stdout=StringIO())
        old.refresh_from_db()
        organizer.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertTrue(organizer.is_active)


class EmailHintTests(TestCase):
    def test_account_is_invited_to_confirm_an_email(self):
        user = make_user("0500000010", "Koffi Yao")
        self.client.force_login(user)
        resp = self.client.get(reverse("events:dashboard"))
        self.assertContains(resp, "Confirmer mon adresse")
        self.assertContains(resp, "Supprimer mon compte")
        user.email, user.email_verified_at = "koffi@example.com", timezone.now()
        user.save()
        self.assertNotContains(self.client.get(reverse("events:dashboard")), "Confirmer mon adresse")
