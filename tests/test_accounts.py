from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from accounts.models import PhoneCode, User
from accounts.phone import normalize_phone
from accounts.sms import MemoryBackend

from .helpers import last_code, sms_memory


class PhoneTests(TestCase):
    def test_local_ivorian_number(self):
        self.assertEqual(normalize_phone("07 08 09 10 11"), "+2250708091011")

    def test_international_numbers(self):
        self.assertEqual(normalize_phone("+33 6 12 34 56 78"), "+33612345678")
        self.assertEqual(normalize_phone("002250708091011"), "+2250708091011")

    def test_invalid(self):
        with self.assertRaises(ValidationError):
            normalize_phone("abc")


@sms_memory
class LoginTests(TestCase):
    def setUp(self):
        MemoryBackend.outbox.clear()

    def test_sms_login_creates_account(self):
        self.client.post(reverse("accounts:login"), {"phone": "0700000001"})
        code = last_code("+2250700000001")
        self.assertIsNotNone(code)
        resp = self.client.post(reverse("accounts:verify"), {"code": code})
        # Un nouveau compte n'organise rien : il arrive sur ses invitations.
        self.assertRedirects(resp, reverse("events:dashboard"), target_status_code=302)
        self.assertRedirects(self.client.get(reverse("events:dashboard")), reverse("events:my_invitations"))
        self.assertTrue(User.objects.filter(phone="+2250700000001").exists())

    def test_wrong_code_refused_and_attempts_limited(self):
        self.client.post(reverse("accounts:login"), {"phone": "0700000001"})
        good = last_code("+2250700000001")
        bad = "000000" if good != "000000" else "111111"
        for _ in range(5):
            self.client.post(reverse("accounts:verify"), {"code": bad})
        resp = self.client.post(reverse("accounts:verify"), {"code": good})
        self.assertEqual(resp.status_code, 200)  # bloqué après 5 essais
        self.assertFalse(PhoneCode.verify("+2250700000001", good))

    def test_code_is_hashed(self):
        code = PhoneCode.issue("+2250700000009")
        self.assertNotIn(code, PhoneCode.objects.get().code_hash)


@sms_memory
class PhoneChangeTests(TestCase):
    def setUp(self):
        from events.models import Guest

        from .helpers import make_event

        MemoryBackend.outbox.clear()
        self.user = User.objects.create_user("0700000001", "Awa Koné")
        self.event = make_event(self.user)
        other = User.objects.create_user("0700000009", "Yao Kouassi")
        self.other_event = make_event(other, title="Anniversaire de Yao")
        self.guest = Guest.objects.create(
            event=self.other_event, user=self.user, name="Awa Koné", phone=self.user.phone, status="confirme"
        )
        self.client.force_login(self.user)
        # Étape 1 : l'ancien numéro, sans code.
        self.client.post(reverse("accounts:phone_change"), {"phone": "07 00 00 00 01"})

    def _change(self, phone="0500000050"):
        self.client.post(reverse("accounts:phone_change"), {"phone": phone})
        return self.client.post(reverse("accounts:phone_change_verify"), {"code": last_code(normalize_phone(phone))})

    def test_change_keeps_events_and_invitations(self):
        resp = self._change()
        self.assertRedirects(resp, reverse("events:dashboard"))
        self.user.refresh_from_db()
        self.guest.refresh_from_db()
        self.assertEqual(self.user.phone, "+2250500000050")
        self.assertEqual(self.guest.phone, "+2250500000050")
        self.assertEqual(list(self.user.owned_events.all()), [self.event])
        # L'ancien numéro est prévenu.
        self.assertTrue(any(p == "+2250700000001" and "remplacé" in m for p, m in MemoryBackend.outbox))
        # Connexion avec le nouveau numéro : même compte.
        self.client.logout()
        self.client.post(reverse("accounts:login"), {"phone": "0500000050"})
        self.client.post(reverse("accounts:verify"), {"code": last_code("+2250500000050")})
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(User.objects.count(), 2)

    def test_wrong_code_changes_nothing(self):
        self.client.post(reverse("accounts:phone_change"), {"phone": "0500000050"})
        good = last_code("+2250500000050")
        bad = "000000" if good != "000000" else "111111"
        resp = self.client.post(reverse("accounts:phone_change_verify"), {"code": bad})
        self.assertContains(resp, "Code incorrect ou expiré.")
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, "+2250700000001")

    def test_number_of_another_account_is_refused(self):
        resp = self.client.post(reverse("accounts:phone_change"), {"phone": "0700000009"})
        self.assertContains(resp, "déjà utilisé par un autre compte")
        resp = self.client.post(reverse("accounts:phone_change"), {"phone": "0700000001"})
        self.assertContains(resp, "déjà votre numéro actuel")
        self.assertEqual(MemoryBackend.outbox, [])

    def test_number_taken_meanwhile_is_refused(self):
        self.client.post(reverse("accounts:phone_change"), {"phone": "0500000050"})
        User.objects.create_user("0500000050", "Quelqu'un")
        self.client.post(reverse("accounts:phone_change_verify"), {"code": last_code("+2250500000050")})
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, "+2250700000001")

    def test_requires_login(self):
        self.client.logout()
        resp = self.client.get(reverse("accounts:phone_change"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), resp["Location"])


@sms_memory
class CurrentPhoneCheckTests(TestCase):
    """Avant de changer de numéro, l'utilisateur retape celui de son compte."""

    def setUp(self):
        MemoryBackend.outbox.clear()
        self.user = User.objects.create_user("0700000001", "Awa Koné")
        User.objects.create_user("0700000009", "Yao Kouassi")
        self.client.force_login(self.user)
        self.url = reverse("accounts:phone_change")

    def test_new_number_form_hidden_until_current_number_given(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, "Votre numéro actuel")
        self.assertNotContains(resp, "Nouveau numéro")
        self.assertNotContains(resp, "0700000001")
        # Sauter l'étape : le nouveau numéro est traité comme l'ancien, et refusé.
        self.client.post(self.url, {"phone": "0500000050"})
        self.assertEqual(MemoryBackend.outbox, [])
        self.assertRedirects(self.client.get(reverse("accounts:phone_change_verify")), self.url)

    def test_another_accounts_number_is_refused(self):
        resp = self.client.post(self.url, {"phone": "0700000009"})
        self.assertContains(resp, "ne correspond pas à votre compte")
        self.assertNotContains(self.client.get(self.url), "Nouveau numéro")

    def test_correct_number_opens_change_without_sms(self):
        resp = self.client.post(self.url, {"phone": "+225 07 00 00 00 01"})
        self.assertRedirects(resp, self.url)
        self.assertContains(self.client.get(self.url), "Nouveau numéro")
        self.assertEqual(MemoryBackend.outbox, [])

    def test_access_expires(self):
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone

        self.client.post(self.url, {"phone": "0700000001"})
        later = timezone.now() + timedelta(minutes=11)
        with mock.patch("accounts.views.timezone.now", return_value=later):
            self.assertContains(self.client.get(self.url), "Votre numéro actuel")

    def test_too_many_errors_logs_out(self):
        for _ in range(5):
            self.client.post(self.url, {"phone": "0500000077"})
        resp = self.client.get(self.url)
        self.assertRedirects(resp, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)
