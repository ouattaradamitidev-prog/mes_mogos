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
