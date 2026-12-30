"""Payments are confirmed only by the provider's own record of the payment."""
from unittest.mock import Mock, patch

import requests
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from device.models import Device
from order.models import Order
from payment.models import Payment, PaymentGateway
from restaurant.models import Restaurant


def provider_response(payload, status_code=200):
    response = Mock(status_code=status_code)
    response.json.return_value = payload
    return response


class ProviderConfirmationBase(TestCase):
    provider = "paytabs"
    credentials = {"profile_id": "123456", "server_key": "test-server-key"}

    def setUp(self):
        self.restaurant, self.device = self.make_restaurant("one")
        self.gateway = self.make_gateway(self.restaurant)
        self.order, self.payment = self.make_payment(self.restaurant, self.device, "TXN_1")
        self.client = APIClient()

    def make_restaurant(self, name):
        owner = User.objects.create_user(
            email=f"confirm-{name}@example.com",
            username=f"Confirm {name}",
            password="password",
            role="owner",
        )
        restaurant = Restaurant.objects.create(
            resturent_name=f"Confirm {name}",
            location="Dubai",
            phone_number=f"+97150000{owner.id:04d}",
            owner=owner,
        )
        with patch("device.models.Device.generate_qr_code"):
            device = Device.objects.create(table_name="Table 1", user=owner, restaurant=restaurant)
        return restaurant, device

    def make_gateway(self, restaurant):
        gateway = PaymentGateway.objects.create(
            restaurant=restaurant,
            provider=self.provider,
            is_enabled=True,
            is_active=True,
            connection_status="connected",
        )
        gateway.set_credentials(self.credentials)
        gateway.save()
        return gateway

    def make_payment(self, restaurant, device, transaction_id):
        order = Order.objects.create(
            restaurant=restaurant,
            device=device,
            status="pending",
            payment_status="unpaid",
            total_price="50.00",
        )
        payment = Payment.objects.create(
            device=device,
            restaurant=restaurant,
            order=order,
            provider=self.provider,
            transaction_id=transaction_id,
            amount="50.00",
            status="pending",
            raw_response={
                "_client_success_url": "https://customer.example/thankyou",
                "_client_cancel_url": "https://customer.example/dashboard/orders/",
            },
        )
        return order, payment

    def verify(self, **body):
        return self.client.post("/api/customer/payment/verify/", body, format="json")

    def assert_paid(self, paid):
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.status == "completed", paid)
        self.assertEqual(self.order.payment_status == "paid", paid)


class PayTabsConfirmationTests(ProviderConfirmationBase):
    @staticmethod
    def record(response_status, transaction_id="TXN_1"):
        return provider_response({
            "tran_ref": transaction_id,
            "cart_amount": "50.00",
            "payment_result": {"response_status": response_status},
        })

    @patch("payment.adapters.requests.post")
    def test_verify_uses_provider_record_over_request_status(self, post):
        post.return_value = self.record("P")
        for extra in (
            {"respStatus": "A"},
            {"response_status": "A"},
            {"payment_result": {"response_status": "A"}, "cart_amount": "50.00"},
        ):
            with self.subTest(extra=extra):
                self.verify(session_id="TXN_1", **extra)
                self.assert_paid(False)

    @patch("payment.adapters.requests.post")
    def test_verify_completes_when_provider_confirms(self, post):
        post.return_value = self.record("A")
        response = self.verify(session_id="TXN_1")
        self.assertEqual(response.status_code, 200)
        self.assert_paid(True)

    @patch("payment.adapters.requests.post")
    def test_webhook_uses_provider_record_over_body_status(self, post):
        post.return_value = self.record("P")
        self.client.post(
            f"/api/payment-providers/paytabs/webhook/{self.gateway.id}/",
            {"tran_ref": "TXN_1", "cart_amount": "50.00", "payment_result": {"response_status": "A"}},
            format="json",
        )
        self.assert_paid(False)

    @patch("payment.adapters.requests.post")
    def test_webhook_completes_when_provider_confirms(self, post):
        post.return_value = self.record("A")
        response = self.client.post(
            f"/api/payment-providers/paytabs/webhook/{self.gateway.id}/",
            {"tran_ref": "TXN_1", "payment_result": {"response_status": "A"}},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assert_paid(True)

    @patch("payment.adapters.requests.post")
    def test_webhook_cannot_settle_another_restaurants_payment(self, post):
        post.return_value = self.record("A")
        other, _ = self.make_restaurant("two")
        other_gateway = self.make_gateway(other)
        self.client.post(
            f"/api/payment-providers/paytabs/webhook/{other_gateway.id}/",
            {"tran_ref": "TXN_1", "payment_result": {"response_status": "A"}},
            format="json",
        )
        self.assert_paid(False)


@override_settings(PAYME_API_BASE_URL="https://payme.test", PAYME_WEBHOOK_SECRET="")
class PaymeConfirmationTests(ProviderConfirmationBase):
    provider = "payme"
    credentials = {"merchant_id": "merchant", "api_key": "test-api-key"}
    return_url = "/api/customer/payment/payme/return/"
    webhook_url = "/api/customer/payment/webhook/payme/"

    @patch("payment.adapters.requests.get")
    def test_verify_uses_provider_record_over_request_status(self, get):
        get.return_value = provider_response({"status": "pending"})
        self.verify(transaction_id="TXN_1", status="completed")
        self.assert_paid(False)

    @patch("payment.adapters.requests.get")
    def test_return_uses_provider_record_over_query_status(self, get):
        get.return_value = provider_response({"status": "pending"})
        response = self.client.get(self.return_url, {"transaction_id": "TXN_1", "status": "paid"})
        self.assertIn("payment=pending", response["Location"])
        self.assert_paid(False)

    @patch("payment.adapters.requests.get")
    def test_return_redirects_to_thank_you_when_provider_confirms(self, get):
        get.return_value = provider_response({"status": "paid", "amount": 50})
        response = self.client.get(self.return_url, {"transaction_id": "TXN_1", "status": "paid"})
        self.assertIn("/thankyou?session_id=TXN_1", response["Location"])
        self.assert_paid(True)

    @patch("payment.adapters.requests.get")
    def test_return_fails_payment_when_provider_reports_failure(self, get):
        get.return_value = provider_response({"status": "failed"})
        response = self.client.get(self.return_url, {"transaction_id": "TXN_1", "status": "failed"})
        self.assertIn("payment=failed", response["Location"])
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "failed")

    @patch("payment.adapters.requests.get", side_effect=requests.RequestException("down"))
    def test_return_keeps_payment_pending_during_provider_outage(self, _get):
        response = self.client.get(self.return_url, {"transaction_id": "TXN_1", "status": "paid"})
        self.assertIn("payment=pending", response["Location"])
        self.assert_paid(False)

    @patch("payment.adapters.requests.get")
    def test_webhook_uses_provider_record_over_body_status(self, get):
        get.return_value = provider_response({"status": "pending"})
        self.client.post(self.webhook_url, {"id": "TXN_1", "status": "paid"}, format="json")
        self.assert_paid(False)

    @patch("payment.adapters.requests.get")
    def test_webhook_completes_when_provider_confirms(self, get):
        get.return_value = provider_response({"status": "paid", "amount": 50})
        response = self.client.post(self.webhook_url, {"id": "TXN_1", "status": "paid"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assert_paid(True)

    @override_settings(PAYME_WEBHOOK_SECRET="payme-test-secret")
    @patch("payment.adapters.requests.get")
    def test_webhook_requires_signature_when_secret_is_configured(self, get):
        get.return_value = provider_response({"status": "paid", "amount": 50})
        response = self.client.post(self.webhook_url, {"id": "TXN_1", "status": "paid"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assert_paid(False)


class StripeConfirmationTests(ProviderConfirmationBase):
    provider = "stripe"
    credentials = {"publishable_key": "pk_test_x", "secret_key": "sk_test_x"}

    @patch("payment.adapters.stripe.checkout.Session.retrieve")
    def test_verify_checks_this_payments_own_session(self, retrieve):
        def session(session_id):
            paid = session_id == "cs_other_paid"
            return Mock(id=session_id, payment_status="paid" if paid else "unpaid", amount_total=5000)

        retrieve.side_effect = session
        self.verify(**{"cko-session-id": "TXN_1", "session_id": "cs_other_paid"})
        retrieve.assert_called_once_with("TXN_1")
        self.assert_paid(False)

    @patch("payment.adapters.stripe.checkout.Session.retrieve")
    def test_verify_completes_for_paid_session(self, retrieve):
        retrieve.return_value = Mock(id="TXN_1", payment_status="paid", amount_total=5000)
        self.assertEqual(self.verify(session_id="TXN_1").status_code, 200)
        self.assert_paid(True)


@patch("payment.adapters.requests.get")
class CheckoutConfirmationTests(ProviderConfirmationBase):
    provider = "checkout"
    credentials = {"public_key": "pk_x", "secret_key": "sk_x"}

    def test_verify_checks_this_payments_own_session(self, get):
        get.return_value = provider_response({"status": "Payment Pending"})
        self.verify(**{"cko-session-id": "TXN_1", "session_id": "hpp_other"})
        self.assertTrue(get.call_args.args[0].endswith("/hosted-payments/TXN_1"))
