"""Un seul paiement en cours par événement, et pas d'argent perdu si
l'organisateur paie deux fois quand même."""

import json

from django.test import TestCase, override_settings
from django.urls import reverse

from events import payments
from events.models import Payment, Plan

from .helpers import make_event, make_user


class PendingBackend:
    """Agrégateur de test : la transaction reste en attente."""

    cancelled = []

    def start(self, request, payment):
        return "/paiement-externe/"

    def verify(self, payload):
        return None

    def cancel(self, payment):
        PendingBackend.cancelled.append(payment.reference)


class BrokenCancelBackend(PendingBackend):
    def cancel(self, payment):
        raise ConnectionError("agrégateur injoignable")


payments.BACKENDS["test_attente"] = PendingBackend
payments.BACKENDS["test_panne"] = BrokenCancelBackend


@override_settings(PAYMENT_BACKEND="test_attente")
class SupersededPaymentTests(TestCase):
    def setUp(self):
        PendingBackend.cancelled = []
        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="decouverte")
        self.client.force_login(self.owner)

    def pay(self, code):
        return self.client.post(reverse("events:pay", args=[self.event.slug, code]))

    def test_new_payment_cancels_the_pending_one(self):
        self.pay("essentiel")
        first = Payment.objects.get()
        self.pay("premium")
        first.refresh_from_db()
        self.assertEqual(first.status, Payment.Status.CANCELLED)
        self.assertEqual(PendingBackend.cancelled, [first.reference])
        self.assertEqual(self.event.payments.filter(status=Payment.Status.PENDING).count(), 1)
        self.event.refresh_from_db()
        self.assertEqual(self.event.plan.code, "decouverte")  # rien de payé, rien d'activé

    @override_settings(PAYMENT_BACKEND="test_panne")
    def test_provider_failure_does_not_block_the_new_payment(self):
        self.pay("essentiel")
        with self.assertLogs("mesmogos", "ERROR"):
            resp = self.pay("premium")
        self.assertRedirects(resp, "/paiement-externe/", fetch_redirect_response=False)
        self.assertEqual(self.event.payments.filter(status=Payment.Status.PENDING).get().plan.code, "premium")

    def test_cancelled_payment_paid_anyway_is_flagged_for_refund(self):
        """L'organisateur avait gardé l'ancien onglet ouvert et paie les deux."""
        self.pay("essentiel")
        self.pay("premium")
        old = Payment.objects.get(status=Payment.Status.CANCELLED)
        new = Payment.objects.get(status=Payment.Status.PENDING)
        new.mark_paid("P-2")
        with self.assertLogs("mesmogos", "ERROR"):
            old.mark_paid("P-1")
        old.refresh_from_db()
        new.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.event.plan.code, "premium")
        self.assertEqual(old.status, Payment.Status.PAID)  # l'argent reçu est enregistré
        self.assertEqual((old.refund_amount, new.refund_amount), (15000, 0))
        page = self.client.get(reverse("events:plans", args=[self.event.slug]))
        self.assertContains(page, "15\u00a0000 FCFA vous seront remboursés")

    def test_both_paid_in_the_other_order(self):
        self.pay("essentiel")
        self.pay("premium")
        old = Payment.objects.get(status=Payment.Status.CANCELLED)
        new = Payment.objects.get(status=Payment.Status.PENDING)
        old.mark_paid()
        with self.assertLogs("mesmogos", "ERROR"):
            new.mark_paid()
        new.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.event.plan.code, "premium")
        self.assertEqual(new.refund_amount, 15000)  # 15 000 + 35 000 payés pour 35 000

    def test_normal_upgrade_has_nothing_to_refund(self):
        self.pay("essentiel")
        Payment.objects.get().mark_paid()
        self.pay("premium")
        second = Payment.objects.get(status=Payment.Status.PENDING)
        self.assertEqual(second.amount, 20000)
        second.mark_paid()
        self.assertEqual(sum(p.refund_amount for p in Payment.objects.all()), 0)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.CANCELLED).count(), 0)

    def test_confirming_twice_changes_nothing(self):
        self.pay("essentiel")
        payment = Payment.objects.get()
        payment.mark_paid()
        payment.mark_paid()
        payment.refresh_from_db()
        self.assertEqual(payment.refund_amount, 0)

    def test_admin_payment_goes_through_mark_paid(self):
        """Dans l'administration, un paiement ne se valide que par l'action,
        qui active la formule ; statut et montants ne se modifient pas."""
        from django.contrib.admin.sites import site

        from accounts.models import User

        self.pay("premium")
        payment = Payment.objects.get(status=Payment.Status.PENDING)
        admin = site._registry[Payment]
        staff = User.objects.create_user("0700000099", "Admin", is_staff=True, is_superuser=True)
        self.client.force_login(staff)
        url = reverse("admin:events_payment_change", args=[payment.pk])
        form = self.client.get(url).context["adminform"].form
        for name in ("status", "amount", "plan", "event"):
            self.assertNotIn(name, form.fields)
        self.assertFalse(admin.has_add_permission(None))
        self.client.post(
            reverse("admin:events_payment_changelist"),
            {"action": "confirm_paid", "_selected_action": [payment.pk]},
        )
        payment.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(self.event.plan.code, "premium")

    def test_admin_marks_refund_done(self):
        from django.contrib.admin.sites import site

        self.pay("essentiel")
        self.pay("premium")
        Payment.objects.get(status=Payment.Status.PENDING).mark_paid()
        old = Payment.objects.get(status=Payment.Status.CANCELLED)
        with self.assertLogs("mesmogos", "ERROR"):
            old.mark_paid()
        admin = site._registry[Payment]
        admin.message_user = lambda *a, **k: None
        admin.mark_refunded(None, Payment.objects.all())
        old.refresh_from_db()
        self.assertFalse(old.refund_pending)
        self.assertNotContains(self.client.get(reverse("events:plans", args=[self.event.slug])), "remboursés")


class WebhookTests(TestCase):
    """payment_webhook avec un backend de test : le backend reçoit la requête
    entière, et un montant différent du montant attendu n'active rien."""

    def setUp(self):
        from events.payments import BACKENDS, WebhookResult

        self.owner = make_user("0700000001", "Awa Koné")
        self.event = make_event(self.owner, plan="decouverte")
        self.payment = Payment.objects.create(
            event=self.event, plan=Plan.objects.get(code="premium"), payer=self.owner, amount=35000
        )
        seen = self.seen = []

        class StubBackend:
            def verify(self, request):
                seen.append((request.headers.get("X-Signature"), request.body))
                data = json.loads(request.body)
                return WebhookResult(data["ref"], data["status"], "PROV-1", data.get("amount"))

        BACKENDS["stub"] = StubBackend
        self.addCleanup(BACKENDS.pop, "stub")

    def post(self, **data):
        with self.settings(PAYMENT_BACKEND="stub"):
            return self.client.post(
                reverse("events:payment_webhook"), json.dumps(data),
                content_type="application/json", headers={"X-Signature": "sig"},
            )

    def test_backend_gets_the_whole_request(self):
        self.post(ref=self.payment.reference, status="paye", amount=35000)
        self.assertEqual(self.seen[0][0], "sig")
        self.payment.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.payment.provider_reference, "PROV-1")
        self.assertEqual(self.event.plan.code, "premium")

    def test_wrong_amount_activates_nothing(self):
        with self.assertLogs("mesmogos", "ERROR"):
            resp = self.post(ref=self.payment.reference, status="paye", amount=100)
        self.assertEqual(resp.status_code, 200)
        self.payment.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)
        self.assertEqual(self.event.plan.code, "decouverte")

    def test_failed_payment(self):
        self.post(ref=self.payment.reference, status="echec")
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.FAILED)
