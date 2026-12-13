"""Limites d'envoi des codes et blocage après trop de codes faux."""

from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import limits
from accounts.models import PhoneCode, User
from accounts.sms import MemoryBackend

from .helpers import last_code, sms_memory


def sms_to(phone):
    return [m for p, m in MemoryBackend.outbox if p == phone]


@sms_memory
class SendLimitTests(TestCase):
    def setUp(self):
        MemoryBackend.outbox.clear()

    def _login(self, phone, ip="203.0.113.5"):
        self.client.session.flush()
        return self.client.post(reverse("accounts:login"), {"phone": phone}, REMOTE_ADDR=ip)

    def test_per_number_hourly_limit(self):
        for _ in range(5):
            self._login("0700000001")
        resp = self._login("0700000001")
        self.assertContains(resp, limits.MESSAGES[limits.LIMITED])
        self.assertEqual(len(sms_to("+2250700000001")), 5)

    @override_settings(OTP_MAX_PER_IP_HOUR=3)
    def test_per_ip_limit_across_numbers(self):
        for i in range(3):
            self._login(f"070000001{i}")
        resp = self._login("0700000019")
        self.assertContains(resp, limits.MESSAGES[limits.LIMITED])
        self.assertEqual(len(MemoryBackend.outbox), 3)
        # Une autre connexion n'est pas bloquée.
        self.assertRedirects(self._login("0700000019", ip="198.51.100.7"), reverse("accounts:verify"))

    @override_settings(SMS_CODES_DAILY_MAX=2)
    def test_platform_daily_cap(self):
        self._login("0700000001", ip="203.0.113.1")
        self._login("0700000002", ip="203.0.113.2")
        resp = self._login("0700000003", ip="203.0.113.3")
        self.assertContains(resp, limits.MESSAGES[limits.LIMITED])
        self.assertEqual(len(MemoryBackend.outbox), 2)

    @override_settings(OTP_MAX_PER_IP_HOUR=1)
    def test_guest_registration_is_limited_too(self):
        from .helpers import make_event, make_user

        event = make_event(make_user("0700000099"))
        reception = event.ceremonies.get(name="Réception")
        data = {"name": "Koffi Yao", "attending": "oui", "companions": 0, "ceremonies": [reception.pk]}
        url = reverse("events:register", args=[event.slug])
        self.client.post(url, {**data, "phone": "0500000001"}, REMOTE_ADDR="203.0.113.9")
        self.client.session.flush()
        resp = self.client.post(url, {**data, "phone": "0500000002"}, REMOTE_ADDR="203.0.113.9")
        self.assertContains(resp, limits.MESSAGES[limits.LIMITED])
        self.assertEqual(sms_to("+2250500000002"), [])


@sms_memory
class LockTests(TestCase):
    def setUp(self):
        MemoryBackend.outbox.clear()
        self.phone = "+2250700000001"

    def _wrong(self, good):
        return "000000" if good != "000000" else "111111"

    def test_number_locked_after_too_many_wrong_codes(self):
        # 10 codes faux répartis sur plusieurs codes (on en redemande un à chaque fois).
        for _ in range(2):
            code = PhoneCode.issue(self.phone)
            for _ in range(5):
                self.assertFalse(PhoneCode.verify(self.phone, self._wrong(code)))
        self.assertTrue(PhoneCode.locked(self.phone))
        # Un code juste est refusé, et aucun nouveau code n'est envoyé.
        code = PhoneCode.issue(self.phone)
        self.assertFalse(PhoneCode.verify(self.phone, code))
        resp = self.client.post(reverse("accounts:login"), {"phone": "0700000001"})
        self.assertContains(resp, limits.MESSAGES[limits.LOCKED])
        self.assertEqual(MemoryBackend.outbox, [])

    def test_lock_ends_after_a_day(self):
        code = PhoneCode.issue(self.phone)
        for _ in range(5):
            PhoneCode.verify(self.phone, self._wrong(code))
        code = PhoneCode.issue(self.phone)
        for _ in range(5):
            PhoneCode.verify(self.phone, self._wrong(code))
        PhoneCode.objects.update(created_at=timezone.now() - timedelta(days=1, minutes=1))
        self.assertFalse(PhoneCode.locked(self.phone))

    def test_successful_codes_do_not_count(self):
        for _ in range(12):
            self.assertTrue(PhoneCode.verify(self.phone, PhoneCode.issue(self.phone)))
        self.assertFalse(PhoneCode.locked(self.phone))

    def test_login_page_says_number_is_locked(self):
        self.client.post(reverse("accounts:login"), {"phone": "0700000001"})
        good = last_code(self.phone)
        PhoneCode.objects.update(attempts=10)  # 10 essais faux déjà faits
        resp = self.client.post(reverse("accounts:verify"), {"code": good})
        self.assertContains(resp, limits.MESSAGES[limits.LOCKED])
        self.assertNotIn("_auth_user_id", self.client.session)


@sms_memory
class RecoveryLimitTests(TestCase):
    """Les limites de la récupération restent silencieuses : un message
    différent révélerait qu'un compte existe."""

    @override_settings(OTP_MAX_PER_IP_HOUR=1)
    def test_limit_is_silent(self):
        mail.outbox.clear()
        for phone in ["0700000001", "0700000002"]:
            User.objects.create_user(phone, "Awa Koné", email=f"{phone}@example.com", email_verified_at=timezone.now())
        first = self.client.post(reverse("accounts:recovery"), {"phone": "0700000001"})
        self.client.session.flush()
        second = self.client.post(reverse("accounts:recovery"), {"phone": "0700000002"})
        self.assertEqual(first["Location"], second["Location"])
        self.assertEqual(len(mail.outbox), 1)
        page = self.client.get(reverse("accounts:recovery_code"))
        self.assertNotContains(page, limits.MESSAGES[limits.LIMITED])


class ClientIpTests(TestCase):
    def test_remote_addr_by_default(self):
        req = RequestFactory().get("/", REMOTE_ADDR="203.0.113.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(limits.client_ip(req), "203.0.113.5")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_forwarded_ip_behind_one_proxy_cannot_be_spoofed(self):
        # Le visiteur a ajouté « 1.2.3.4 » lui-même ; nginx a ajouté la vraie IP.
        req = RequestFactory().get("/", REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_FOR="1.2.3.4, 203.0.113.5")
        self.assertEqual(limits.client_ip(req), "203.0.113.5")


class PurgeCodesTests(TestCase):
    def test_old_codes_and_their_ip_are_deleted(self):
        PhoneCode.issue("+2250700000001", ip="203.0.113.5")
        PhoneCode.objects.update(created_at=timezone.now() - timedelta(days=8))
        PhoneCode.issue("+2250700000002", ip="203.0.113.6")
        call_command("purge_expired", stdout=StringIO())
        self.assertEqual(list(PhoneCode.objects.values_list("phone", flat=True)), ["+2250700000002"])

    def test_purge_removes_expired_sessions(self):
        from django.contrib.sessions.backends.db import SessionStore
        from django.contrib.sessions.models import Session

        for age in (-1, 1):  # expirée hier, valable demain
            store = SessionStore()
            store["x"] = age
            store.set_expiry(age * 86400)
            store.save()
        call_command("purge_expired", stdout=StringIO())
        self.assertEqual(Session.objects.count(), 1)
        self.assertGreater(Session.objects.get().expire_date, timezone.now())
