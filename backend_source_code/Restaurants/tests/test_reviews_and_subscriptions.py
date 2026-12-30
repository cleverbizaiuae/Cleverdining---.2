"""Guest reviews, the restaurant's plan, the booking assistant and wallet payments."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.demo_restaurant import build_restaurant
from device.models import GuestSession
from order.models import Order
from payment.models import PaymentGateway
from restaurant.models import Restaurant
from subscription.models import StripeEventLog, Subscription
from vapi.models import Assistance


def signed_in(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class ReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro")
        cls.rival = build_restaurant("rival", phone="+971500100002")

    def review(self, token=None, **data):
        client = APIClient(headers={"X-Guest-Session-Token": token or self.demo.session.session_token})
        return client.post("/api/customer/reviews/create/", {
            "order": self.demo.order.pk, "guest_no": 2, "name": "Lee", "rating": 5, "comment": "Great", **data,
        }, format="json")

    def test_a_guest_reviews_their_order_once(self):
        response = self.review()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.demo.order.review.rating, 5)
        self.assertEqual(self.review().status_code, 400)

    def test_a_guest_can_review_just_after_paying_but_not_much_later(self):
        sessions = GuestSession.objects.filter(pk=self.demo.session.pk)
        sessions.update(is_active=False, last_seen_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.review().status_code, 400)
        sessions.update(last_seen_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.review().status_code, 201)

    def test_ratings_run_from_one_to_five(self):
        for rating in (0, 6, -1, "great"):
            self.assertEqual(self.review(rating=rating).status_code, 400, rating)

    def test_guests_cannot_review_another_tables_order(self):
        self.assertEqual(self.review(token=self.rival.session.session_token).status_code, 400)
        self.assertEqual(self.review(token="nobody").status_code, 400)

    def test_owner_and_manager_read_their_own_reviews(self):
        for role in ("owner", "manager"):
            response = signed_in(self.demo.team[role]).get("/owners/reviews/")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual([row["id"] for row in response.data["results"]], [self.demo.review.pk])
            self.assertEqual(response.data["status"]["overall_rating"], 4)
        self.assertEqual(signed_in(self.demo.team["chef"]).get("/owners/reviews/").status_code, 403)


class SubscriptionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro", with_history=False)

    def stripe_sends(self, kind, data, event_id="evt_1"):
        event = {"id": event_id, "type": kind, "data": {"object": data}}
        with patch("subscription.views.stripe.Webhook.construct_event", return_value=event):
            return APIClient().post("/subscription/stripe-webhook/", event, format="json").status_code

    def subscribe(self, **options):
        plan = {
            "id": "sub_1", "customer": "cus_1", "status": "active", "latest_invoice": "in_1",
            "items": {"data": [{
                "price": {"id": "price_1", "product": "prod_1", "unit_amount": 9900},
                "plan": {"interval": "month", "interval_count": 1}, "current_period_end": 1900000000,
            }]},
        }
        with patch("subscription.views.stripe.Subscription.retrieve", **(options or {"return_value": plan})), \
                patch("subscription.views.stripe.Product.retrieve", return_value={"name": "Growth"}):
            return self.stripe_sends("checkout.session.completed", {
                "customer_email": self.demo.owner.email, "subscription": "sub_1",
            })

    def test_a_purchase_is_recorded_once(self):
        self.assertEqual(self.subscribe(), 200)
        self.assertEqual(self.subscribe(), 200)
        subscription = Subscription.objects.get()
        self.assertEqual((subscription.package_name, subscription.price), ("month 1", 99))
        self.assertEqual(Restaurant.objects.get(pk=self.demo.restaurant.pk).package, "month 1")

    def test_a_purchase_that_failed_is_recorded_when_stripe_tries_again(self):
        self.assertEqual(self.subscribe(side_effect=RuntimeError("Stripe is down")), 500)
        self.assertFalse(StripeEventLog.objects.exists())
        self.assertEqual(self.subscribe(), 200)
        self.assertEqual(Subscription.objects.count(), 1)

    def test_changes_and_cancellation_from_stripe(self):
        self.subscribe()
        self.stripe_sends("customer.subscription.updated", {
            "id": "sub_1", "status": "past_due", "current_period_end": 1900000000,
        }, "evt_2")
        self.assertEqual(Subscription.objects.get().status, "past_due")
        self.stripe_sends("customer.subscription.deleted", {"id": "sub_1"}, "evt_3")
        self.assertFalse(Subscription.objects.get().is_active)
        self.assertIsNone(Restaurant.objects.get(pk=self.demo.restaurant.pk).package)

    def test_unsigned_messages_are_refused(self):
        self.assertEqual(APIClient().post("/subscription/stripe-webhook/", {}, format="json").status_code, 400)

    def test_owner_reads_cancels_and_renews_the_plan(self):
        owner = signed_in(self.demo.owner)
        self.assertEqual(owner.get("/subscription/subscription-status/").data["status"], "no_active_subscription")
        self.assertEqual(owner.post("/subscription/cancel-subscription/").status_code, 404)
        self.subscribe()
        with patch("subscription.views.stripe.Subscription.modify") as modify:
            self.assertEqual(owner.post("/subscription/cancel-subscription/").status_code, 200)
            self.assertTrue(owner.get("/subscription/subscription-status/").data["cancel_at_period_end"])
            self.assertEqual(owner.post("/subscription/renew-subscription/").status_code, 200)
            self.assertFalse(owner.get("/subscription/subscription-status/").data["cancel_at_period_end"])
            self.assertEqual(modify.call_count, 2)

    def test_checkout_opens_the_stripe_page(self):
        owner = signed_in(self.demo.owner)
        url = "/subscription/create-checkout-session/"
        self.assertEqual(owner.post(url, {}, format="json").status_code, 400)
        with patch("subscription.views.stripe.checkout.Session.create", return_value=SimpleNamespace(url="https://s.test")):
            self.assertEqual(owner.post(url, {"price_id": "price_1"}, format="json").data["url"], "https://s.test")


class BookingAssistantTests(TestCase):
    NUMBERS = {"twilio_number": "+15550100", "twilio_account_sid": "AC_synthetic", "twilio_auth_token": "synthetic"}

    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro", with_history=False)
        cls.rival = build_restaurant("rival", phone="+971500100002", with_history=False)

    def test_owner_sets_up_and_changes_the_assistant(self):
        owner = signed_in(self.demo.owner)
        self.assertEqual(owner.get("/owners/get-restaurant-assistance/").status_code, 404)
        reply = Mock(json=Mock(return_value={"id": "vapi_1"}))
        with patch("vapi.views.requests.post", return_value=reply), patch("vapi.views.requests.patch", return_value=reply):
            created = owner.post("/owners/create-assistant/", self.NUMBERS, format="json")
            self.assertEqual(created.status_code, 201, created.data)
            taken = signed_in(self.rival.owner).post("/owners/create-assistant/", self.NUMBERS, format="json")
            self.assertEqual(taken.status_code, 400)
            changed = owner.post("/owners/update-assistant-number/", self.NUMBERS, format="json")
            self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(owner.get("/owners/get-restaurant-assistance/").data["assistant_id"], "vapi_1")
        self.assertEqual(Assistance.objects.get().restaurant, self.demo.restaurant)


class WalletTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro")

    def pay(self, **data):
        return APIClient().post("/api/customer/payment/wallet/confirm/", {
            "order_id": self.demo.order.pk, "wallet_type": "apple_pay", "wallet_token": "synthetic", "amount": 100, **data,
        }, format="json")

    def test_requests_that_cannot_be_paid(self):
        for data, status in (
            ({"wallet_token": ""}, 400), ({"wallet_type": "cheque"}, 400), ({"order_id": 0}, 400),
            ({"order_id": 999999}, 404), ({"amount": "lots"}, 400), ({"amount": 500}, 400), ({"amount": -5}, 400),
            ({"order_id": self.demo.reviewed_order.pk}, 400), ({}, 400),
        ):
            self.assertEqual(self.pay(**data).status_code, status, data)

    def test_wallet_payment_settles_the_order(self):
        gateway = PaymentGateway(
            restaurant=self.demo.restaurant, provider="stripe", key_id="pk_test", is_active=True, is_enabled=True,
            apple_pay_enabled=True,
        )
        gateway.set_credentials({"secret_key": "sk_test_synthetic"})
        gateway.save()
        self.assertEqual(self.pay(wallet_type="google_pay").status_code, 400)
        with patch("payment.wallet_views.WalletPaymentConfirmView._process_wallet_payment",
                   return_value={"status": "completed", "transaction_id": "pi_1"}):
            response = self.pay()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Order.objects.get(pk=self.demo.order.pk).payment_status, "paid")
