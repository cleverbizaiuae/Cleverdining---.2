"""Paystack mobile money (Ghana) integration tests."""

import hashlib
import hmac
import json
from unittest.mock import Mock, patch

from django.test import TestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient, APIRequestFactory

from accounts.models import User
from device.models import Device, GuestSession
from order.models import Order
from payment.adapters import PaystackAdapter
from payment.models import Payment, PaymentGateway, PaymentProviderEvent
from payment.provider_registry import get_provider
from payment.services import PaymentService
from restaurant.models import Restaurant

SECRET = "sk_test_paystack_secret"


def _response(status_code, payload):
    response = Mock()
    response.status_code = status_code
    response.json.return_value = payload
    return response


def _init_response(reference="cd-ref"):
    return _response(
        200,
        {
            "status": True,
            "message": "Authorization URL created",
            "data": {
                "authorization_url": f"https://checkout.paystack.com/{reference}",
                "access_code": "access_123",
                "reference": reference,
            },
        },
    )


def _verify_response(reference, status="success", amount=5000, currency="GHS", channel="mobile_money"):
    return _response(
        200,
        {
            "status": True,
            "message": "Verification successful",
            "data": {
                "id": 987654,
                "reference": reference,
                "status": status,
                "amount": amount,
                "currency": currency,
                "channel": channel,
                "gateway_response": "Approved",
                "metadata": {},
            },
        },
    )


class PaystackTestBase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="paystack-owner@example.com",
            username="Paystack Owner",
            password="password",
            role="owner",
        )
        self.restaurant = Restaurant.objects.create(
            resturent_name="Accra Grill",
            location="Accra",
            phone_number="+233241110000",
            owner=self.owner,
            region="GH",
            currency="GHS",
        )
        with patch("device.models.Device.generate_qr_code"):
            self.device = Device.objects.create(
                table_name="Table 1",
                user=self.owner,
                restaurant=self.restaurant,
            )
        self.session = GuestSession.objects.create(device=self.device, session_token="paystack-guest-token")
        self.order = Order.objects.create(
            restaurant=self.restaurant,
            device=self.device,
            guest_session=self.session,
            status="served",
            payment_status="unpaid",
            total_price="50.00",
        )
        # Stripe stays the restaurant's active card processor; Paystack is added
        # next to it for mobile money.
        self.stripe_gateway = PaymentGateway.objects.create(
            restaurant=self.restaurant,
            provider="stripe",
            is_enabled=True,
            is_active=True,
            connection_status="connected",
        )
        self.stripe_gateway.set_credentials({"publishable_key": "pk_test_x", "secret_key": "sk_test_stripe"})
        self.stripe_gateway.save()
        self.gateway = PaymentGateway.objects.create(
            restaurant=self.restaurant,
            provider="paystack",
            is_enabled=True,
            is_active=False,
            connection_status="connected",
        )
        self.gateway.set_credentials({"public_key": "pk_test_paystack", "secret_key": SECRET})
        self.gateway.save()
        self.stripe_gateway.refresh_from_db()
        self.gateway.refresh_from_db()


class PaystackAdapterTests(PaystackTestBase):
    @patch("payment.adapters.requests.post")
    def test_session_uses_pesewas_mobile_money_channel_and_guest_return_url(self, post):
        post.return_value = _init_response("cd-ref-1")
        adapter = PaystackAdapter(self.gateway)

        result = adapter.create_payment_session(
            self.order,
            "https://guest.example.com/thankyou",
            "https://guest.example.com/dashboard/orders/?payment=cancelled",
            amount="50.25",
            metadata={"bill_id": 7, "requested_method": "mobile_money"},
        )

        url = post.call_args.args[0]
        payload = post.call_args.kwargs["json"]
        headers = post.call_args.kwargs["headers"]
        self.assertEqual(url, "https://api.paystack.co/transaction/initialize")
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(payload["amount"], "5025")
        self.assertEqual(payload["currency"], "GHS")
        self.assertEqual(payload["channels"], ["mobile_money"])
        self.assertEqual(payload["email"], f"order-{self.order.id}@guests.cleverbiz.ai")
        self.assertTrue(payload["reference"].startswith(f"cd-{self.order.id}-"))
        self.assertIn(f"session_id={payload['reference']}", payload["callback_url"])
        self.assertTrue(payload["callback_url"].startswith("https://guest.example.com/thankyou?"))
        self.assertEqual(payload["metadata"]["cancel_action"], "https://guest.example.com/dashboard/orders/?payment=cancelled")
        self.assertEqual(payload["metadata"]["bill_id"], "7")
        self.assertNotIn("requested_method", payload["metadata"])
        self.assertEqual(result["url"], "https://checkout.paystack.com/cd-ref-1")
        self.assertEqual(result["transaction_id"], "cd-ref-1")
        self.assertEqual(result["provider"], "paystack")
        self.assertNotIn("authorization_url", json.dumps(result["raw_response"]))

    @patch("payment.adapters.requests.post")
    def test_session_without_mobile_money_request_allows_cards_too(self, post):
        post.return_value = _init_response()
        PaystackAdapter(self.gateway).create_payment_session(self.order, "https://g/thankyou", "https://g/cancel")
        self.assertEqual(post.call_args.kwargs["json"]["channels"], ["mobile_money", "card"])
        self.assertEqual(post.call_args.kwargs["json"]["amount"], "5000")

    @patch("payment.adapters.requests.post")
    def test_non_ghs_restaurant_is_rejected_before_calling_paystack(self, post):
        self.restaurant.currency = "AED"
        self.restaurant.save(update_fields=["currency"])
        self.order.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, "only available for GHS"):
            PaystackAdapter(self.gateway).create_payment_session(self.order, "https://g/ok", "https://g/cancel")
        post.assert_not_called()

    @patch("payment.adapters.requests.post")
    def test_paystack_error_message_is_surfaced(self, post):
        post.return_value = _response(400, {"status": False, "message": "Invalid key"})
        with self.assertRaisesMessage(ValidationError, "Invalid key"):
            PaystackAdapter(self.gateway).create_payment_session(self.order, "https://g/ok", "https://g/cancel")

    @patch("payment.adapters.requests.get")
    def test_verify_maps_paystack_statuses(self, get):
        adapter = PaystackAdapter(self.gateway)
        cases = {
            "success": "completed",
            "abandoned": "failed",
            "failed": "failed",
            "reversed": "failed",
            "ongoing": "pending",
            "pending": "pending",
            "processing": "pending",
        }
        for paystack_status, expected in cases.items():
            get.return_value = _verify_response("ref-1", status=paystack_status)
            result = adapter.verify_payment({"session_id": "ref-1", "status": "success"})
            self.assertEqual(result["status"], expected, paystack_status)
        self.assertEqual(get.call_args.args[0], "https://api.paystack.co/transaction/verify/ref-1")

    @patch("payment.adapters.requests.get")
    def test_verify_returns_major_units_and_rejects_wrong_currency(self, get):
        adapter = PaystackAdapter(self.gateway)
        get.return_value = _verify_response("ref-2", amount=5025)
        self.assertEqual(adapter.verify_payment({"reference": "ref-2"})["amount"], 50.25)

        get.return_value = _verify_response("ref-2", currency="NGN")
        result = adapter.verify_payment({"reference": "ref-2"})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "currency_mismatch")

    @patch("payment.adapters.requests.get")
    def test_verify_rejects_a_different_reference(self, get):
        get.return_value = _verify_response("someone-elses-ref")
        with self.assertRaisesMessage(ValidationError, "different payment reference"):
            PaystackAdapter(self.gateway).verify_payment({"session_id": "ref-3"})

    def test_health_check_calls_balance_endpoint(self):
        with patch("requests.get") as get:
            get.return_value = _response(200, {"status": True, "data": []})
            result = get_provider("paystack", self.gateway).health_check()
            self.assertTrue(result["ok"])
            self.assertEqual(get.call_args.args[0], "https://api.paystack.co/balance")

            get.return_value = _response(401, {"status": False, "message": "Invalid key"})
            with self.assertRaisesMessage(ValidationError, "Invalid key"):
                get_provider("paystack", self.gateway).health_check()


class PaystackGatewaySelectionTests(PaystackTestBase):
    def test_explicit_mobile_money_uses_paystack_while_stripe_stays_active(self):
        adapter = PaymentService.get_adapter(self.restaurant, provider="paystack")
        self.assertIsInstance(adapter, PaystackAdapter)
        self.assertEqual(adapter.gateway.id, self.gateway.id)

    def test_generic_card_checkout_does_not_fall_back_to_paystack(self):
        adapter = PaymentService.get_adapter(self.restaurant, provider="card")
        self.assertEqual(adapter.gateway.provider, "stripe")

    def test_disconnected_paystack_is_not_used(self):
        self.gateway.connection_status = "disabled"
        self.gateway.save(update_fields=["connection_status"])
        with self.assertRaises(ValidationError):
            PaymentService.get_adapter(self.restaurant, provider="paystack")


@patch("payment.services.async_to_sync", return_value=lambda *args, **kwargs: None)
class PaystackCheckoutFlowTests(PaystackTestBase):
    @patch("payment.adapters.requests.get")
    @patch("payment.adapters.requests.post")
    def test_guest_mobile_money_checkout_then_verify_marks_order_paid(self, post, get, _async):
        post.return_value = _init_response("cd-flow-ref")
        client = APIClient()

        response = client.post(
            f"/api/customer/create-checkout-session/{self.order.id}/",
            {"provider": "paystack"},
            format="json",
            HTTP_X_GUEST_SESSION_TOKEN=self.session.session_token,
            HTTP_ORIGIN="https://guest.example.com",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["url"], "https://checkout.paystack.com/cd-flow-ref")
        self.assertEqual(post.call_args.kwargs["json"]["channels"], ["mobile_money"])
        payment = Payment.objects.get(transaction_id="cd-flow-ref")
        self.assertEqual(payment.provider, "paystack")
        self.assertEqual(payment.status, "pending")

        # Guest still approving the prompt on their phone.
        get.return_value = _verify_response("cd-flow-ref", status="ongoing")
        pending = client.post("/api/customer/payment/verify/", {"session_id": "cd-flow-ref"}, format="json")
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.json()["status"], "pending")

        get.return_value = _verify_response("cd-flow-ref", status="success", amount=5000)
        verified = client.post("/api/customer/payment/verify/", {"session_id": "cd-flow-ref"}, format="json")

        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertTrue(verified.json()["fully_paid"])
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, "completed")
        self.assertEqual(self.order.payment_status, "paid")

    @patch("payment.adapters.requests.get")
    def test_underpaid_confirmation_is_not_accepted(self, get, _async):
        payment = Payment.objects.create(
            device=self.device,
            restaurant=self.restaurant,
            order=self.order,
            provider="paystack",
            transaction_id="cd-under-ref",
            amount="50.00",
            status="pending",
        )
        get.return_value = _verify_response("cd-under-ref", amount=100)
        with self.assertRaises(ValidationError):
            PaymentService.verify_payment(payment, {"session_id": "cd-under-ref"})
        payment.refresh_from_db()
        self.assertNotEqual(payment.status, "completed")


@patch("payment.services.async_to_sync", return_value=lambda *args, **kwargs: None)
class PaystackWebhookTests(PaystackTestBase):
    def setUp(self):
        super().setUp()
        self.factory = APIRequestFactory()
        self.payment = Payment.objects.create(
            device=self.device,
            restaurant=self.restaurant,
            order=self.order,
            provider="paystack",
            transaction_id="cd-webhook-ref",
            amount="50.00",
            status="pending",
        )

    def _request(self, event="charge.success", status="success", amount=5000, secret=SECRET):
        body = json.dumps(
            {
                "event": event,
                "data": {
                    "id": 555,
                    "reference": "cd-webhook-ref",
                    "status": status,
                    "amount": amount,
                    "currency": "GHS",
                    "channel": "mobile_money",
                    "metadata": {"order_id": str(self.order.id)},
                },
            }
        ).encode("utf-8")
        signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha512).hexdigest()
        return self.factory.post(
            f"/api/payment-providers/paystack/webhook/{self.gateway.id}/",
            data=body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )

    def test_signed_charge_success_settles_order_and_replay_is_rejected(self, _async):
        first = PaymentService.handle_gateway_webhook("paystack", self.gateway.id, self._request())
        self.assertEqual(first["status"], "completed")
        self.assertFalse(first["replay_detected"])
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.status, "completed")
        self.assertEqual(self.order.payment_status, "paid")

        replay = PaymentService.handle_gateway_webhook("paystack", self.gateway.id, self._request())
        self.assertTrue(replay["replay_detected"])
        self.assertTrue(
            PaymentProviderEvent.objects.filter(
                gateway=self.gateway, provider_event_id="charge.success:cd-webhook-ref", replay_detected=True
            ).exists()
        )

    def test_bad_signature_is_rejected_and_payment_untouched(self, _async):
        with self.assertRaisesMessage(ValidationError, "Invalid Paystack webhook signature"):
            PaymentService.handle_gateway_webhook("paystack", self.gateway.id, self._request(secret="sk_wrong"))
        self.payment.refresh_from_db()
        self.gateway.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")
        self.assertEqual(self.gateway.webhook_status, "failing")

    def test_other_events_are_ignored(self, _async):
        result = PaymentService.handle_gateway_webhook(
            "paystack", self.gateway.id, self._request(event="transfer.success")
        )
        self.assertEqual(result["status"], "ignored")
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_webhook_endpoint_returns_200(self, _async):
        body_request = self._request()
        response = APIClient().post(
            f"/api/payment-providers/paystack/webhook/{self.gateway.id}/",
            data=body_request.body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=body_request.headers["X-Paystack-Signature"],
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "completed")
