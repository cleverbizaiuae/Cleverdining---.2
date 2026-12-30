"""Paying at the table: whole bill, tips, equal splits and own dishes, online and in cash."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from core.demo_restaurant import build_restaurant
from device.models import GuestSession
from order.models import Order, OrderItem
from order.serializers import OrderDetailSerializer
from payment.models import Payment, PaymentGateway, PaymentProviderEvent
from payment.services import PaymentService
from restaurant.models import BrandConfig

BULK = "/api/customer/create-bulk-checkout-session/"


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"))


class CheckoutTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro", with_history=False)
        cls.restaurant, cls.table = cls.demo.restaurant, cls.demo.tables[0]
        cls.gateway = PaymentGateway(
            restaurant=cls.restaurant, provider="stripe", is_active=True, is_enabled=True,
            connection_status="connected",
        )
        cls.gateway.key_id = "pk_test_synthetic"
        cls.gateway.set_credentials({"secret_key": "sk_test_synthetic", "webhook_secret": "whsec_synthetic"})
        cls.gateway.save()
        cls.restaurant.default_payment_provider = "stripe"
        cls.restaurant.save()

    def setUp(self):
        self.session = GuestSession.objects.create(device=self.table, session_token="ana")
        self.guest = APIClient(headers={"X-Guest-Session-Token": "ana"})
        self.cashier = APIClient()
        self.cashier.force_authenticate(self.demo.owner)
        self.charged = []

        def hosted_page(adapter, order, success_url, cancel_url, amount=None, metadata=None):
            self.charged.append(money(amount))
            return {"url": "https://pay.example.test/", "provider": "stripe", "transaction_id": f"cs_{uuid4().hex}"}

        hosted = patch("payment.adapters.StripeAdapter.create_payment_session", hosted_page)
        hosted.start()
        self.addCleanup(hosted.stop)

    def order(self, total=100, status="pending", session=None, **fields):
        session = session or self.session
        order = Order.objects.create(
            restaurant=self.restaurant, device=session.device, guest_session=session, business_day=self.demo.day,
            total_price=total, status=status, **fields,
        )
        OrderItem.objects.create(order=order, item=self.demo.menu["Truffle Pasta"], quantity=1, price=total)
        return order

    def checkout(self, client=None, **data):
        response = (client or self.guest).post(BULK, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return Payment.objects.latest("id")

    def pay(self, payment):
        """The provider confirms the card payment."""
        result = PaymentService._finalize_completed_payment(
            payment, {"status": "completed", "amount": float(payment.amount)}, already_verified=True,
        )
        return result

    def take_cash(self, order):
        response = self.cashier.patch(f"/owners/orders/confirm-cash/{order.pk}/", format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def assertOrder(self, order, paid, total=None, state=None, status=None):
        order.refresh_from_db()
        self.assertEqual(money(order.amount_paid), money(paid))
        if total is not None:
            self.assertEqual(money(order.total_price), money(total))
        if state:
            self.assertEqual(order.payment_status, state)
        if status:
            self.assertEqual(order.status, status)


class EqualSplitTests(CheckoutTestCase):
    def test_pay_first_order_stays_open_until_every_share_is_paid(self):
        order = self.order(100, status="awaiting_payment")
        first = self.pay(self.checkout(split_count=2))
        self.assertFalse(first["fully_paid"])
        self.assertEqual(money(first["remaining_amount"]), 50)
        self.assertOrder(order, 50, state="partially_paid", status="awaiting_payment")

        second = self.pay(self.checkout(split_count=2))
        self.assertTrue(second["fully_paid"])
        self.assertOrder(order, 100, state="paid", status="pending")

    def test_the_kitchen_hears_about_the_order_when_the_last_share_is_paid(self):
        order = self.order(100, status="awaiting_payment")
        with patch.object(PaymentService, "_emit_order_update") as told:
            self.pay(self.checkout(split_count=2))
            self.assertEqual([call.kwargs["event_type"] for call in told.call_args_list], ["order_paid"])
            told.reset_mock()
            self.pay(self.checkout(split_count=2))
        self.assertEqual([call.kwargs["event_type"] for call in told.call_args_list], ["order_created"])
        self.assertEqual(told.call_args.args[0].pk, order.pk)

    def test_every_guest_pays_the_same_share_and_no_cent_is_left(self):
        order = self.order(100)
        for _ in range(3):
            result = self.pay(self.checkout(split_count=3))
        self.assertEqual(self.charged, [money("33.34"), money("33.34"), money("33.32")])
        self.assertTrue(result["fully_paid"])
        self.assertOrder(order, 100, state="paid")

    def test_split_covers_every_order_at_the_table(self):
        pasta, salmon = self.order(40), self.order(60)
        friend = GuestSession.objects.create(device=self.table, session_token="ben")
        juice = self.order(20, session=friend)
        self.pay(self.checkout(split_count=2))
        for order, paid in ((pasta, 20), (salmon, 30), (juice, 10)):
            self.assertOrder(order, paid, state="partially_paid")
        self.pay(self.checkout(split_count=2))
        for order, paid in ((pasta, 40), (salmon, 60), (juice, 20)):
            self.assertOrder(order, paid, state="paid")

    def test_an_order_paid_before_the_split_stays_paid_and_is_not_counted_twice(self):
        paid = self.order(40, amount_paid=40, payment_status="paid")
        open_order = self.order(100)
        result = self.pay(self.checkout(split_count=2))
        self.assertFalse(result["fully_paid"])
        self.assertOrder(open_order, 50, state="partially_paid")
        self.assertOrder(paid, 40, state="paid")

    def test_one_confirmation_received_twice_counts_once(self):
        order = self.order(100)
        payment = self.checkout(split_count=4, tip_amount=5)
        self.pay(payment)
        again = self.pay(payment)
        self.assertTrue(again["idempotent"])
        self.assertOrder(order, 30, total=105)

    def test_shares_paid_in_cash(self):
        order = self.order(90, status="awaiting_payment")
        for paid in (30, 60, 90):
            share = self.checkout(split_count=3, provider="cash")
            self.assertEqual(share.amount, 30)
            result = self.take_cash(order)
            self.assertEqual(result["fully_paid"], paid == 90)
        self.assertOrder(order, 90, state="paid", status="pending")
        self.session.refresh_from_db()
        self.assertFalse(self.session.is_active)

    def test_screens_show_each_orders_own_share_and_the_cash_to_collect(self):
        def shown(order):
            row = OrderDetailSerializer(Order.objects.get(pk=order.pk)).data
            return row["amount_paid"], row["remaining_amount"], row["is_fully_paid"], row["cash_due"]

        hummus, lamb = self.order(25), self.order(81)
        self.checkout(split_count=2, provider="cash", tip_amount="5.30")
        lamb.refresh_from_db()
        asked, other = (lamb, hummus) if lamb.payment_status == "pending_cash" else (hummus, lamb)
        self.assertEqual(shown(asked)[3], "58.30")
        self.assertIsNone(shown(other)[3])

        self.take_cash(asked)
        rows = [shown(hummus), shown(lamb)]
        self.assertEqual(sum(money(row[1]) for row in rows), 53)
        self.assertEqual([row[2:] for row in rows], [(False, None), (False, None)])

        self.checkout(split_count=2, provider="cash")
        self.take_cash(Order.objects.get(payment_status="pending_cash"))
        self.assertEqual([shown(order)[1:3] for order in (hummus, lamb)], [("0.00", True)] * 2)

    def test_share_count_must_be_a_number(self):
        self.order()
        self.assertEqual(self.guest.post(BULK, {"split_count": "two"}, format="json").status_code, 400)


class TipTests(CheckoutTestCase):
    def test_tip_on_the_whole_bill_is_charged_and_recorded(self):
        first, last = self.order(40), self.order(60)
        payment = self.checkout(tip_amount=15)
        self.assertEqual(self.charged, [money(115)])
        self.assertEqual((payment.amount, payment.tip_amount), (115, 15))
        result = self.pay(payment)
        self.assertTrue(result["fully_paid"])
        for order in (first, last):
            order.refresh_from_db()
            self.assertEqual((order.payment_status, order.amount_paid), ("paid", order.total_price))
        self.assertEqual(first.tip_amount + last.tip_amount, 15)
        self.assertEqual(first.total_price + last.total_price, 115)

    def test_a_tip_on_an_abandoned_checkout_does_not_stay_on_the_bill(self):
        order = self.order(100)
        self.checkout(tip_amount=20)
        self.assertOrder(order, 0, total=100)
        self.pay(self.checkout())
        self.assertOrder(order, 100, total=100, state="paid")

    def test_each_sharer_adds_their_own_tip(self):
        order = self.order(100)
        self.pay(self.checkout(split_count=2, tip_amount=5))
        self.assertOrder(order, 55, total=105, state="partially_paid")
        self.pay(self.checkout(split_count=2, tip_amount=10))
        self.assertEqual(self.charged, [money(55), money(60)])
        self.assertOrder(order, 115, total=115, state="paid")
        self.assertEqual(order.tip_amount, 15)

    def test_cash_tip_is_in_the_amount_staff_collect(self):
        order = self.order(100)
        self.checkout(provider="cash", tip_amount=10)
        self.assertOrder(order, 0, total=110, state="pending_cash")
        self.take_cash(order)
        self.assertOrder(order, 110, total=110, state="paid")
        self.assertEqual(order.payments.get(status="completed").amount, 110)

    def test_a_new_cash_request_replaces_the_earlier_tip(self):
        order = self.order(100)
        self.checkout(provider="cash", tip_amount=10)
        self.checkout(provider="cash", tip_amount=20)
        self.assertOrder(order, 0, total=120)
        self.checkout(provider="cash")
        self.assertOrder(order, 0, total=100)
        self.assertEqual(order.payments.filter(status="pending").count(), 1)

    def test_cash_share_with_a_tip(self):
        order = self.order(100)
        self.checkout(provider="cash", split_count=2, tip_amount=5)
        self.take_cash(order)
        self.assertOrder(order, 55, total=105, state="partially_paid")

    def test_invalid_tips_are_refused(self):
        order = self.order()
        for tip in (-1, "abc", "NaN", "Infinity"):
            for url in (BULK, f"/api/customer/create-checkout-session/{order.pk}/"):
                with self.subTest(tip=tip, url=url):
                    response = self.guest.post(url, {"tip_amount": tip}, format="json")
                    self.assertEqual(response.status_code, 400)
        self.assertFalse(Payment.objects.exists())


class OwnDishesTests(CheckoutTestCase):
    def setUp(self):
        super().setUp()
        self.meal = self.order(40)
        OrderItem.objects.create(order=self.meal, item=self.demo.menu["Grilled Salmon"], quantity=1, price=60)
        self.meal.total_price = 100
        self.meal.save()

    def pay_dish(self, name, **data):
        summary = self.guest.get(f"/api/customer/payment/bill-summary/{self.meal.pk}/").data
        dish = next(row for row in summary["items"] if row["item_name"] == name)
        response = self.guest.post(f"/api/customer/create-checkout-session/{self.meal.pk}/", {
            "split_type": "my_items", "selected_items": [{"bill_item_id": dish["bill_item_id"], "quantity": 1}], **data,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return Payment.objects.latest("id")

    def test_two_guests_pay_for_their_own_dishes_with_a_tip(self):
        payment = self.pay_dish("Truffle Pasta", tip_amount=4)
        self.assertEqual((payment.amount, payment.tip_amount), (44, 4))
        self.assertOrder(self.meal, 0, total=100)
        self.pay(payment)
        self.assertOrder(self.meal, 44, total=104, state="partially_paid")
        self.pay(self.pay_dish("Grilled Salmon"))
        self.assertOrder(self.meal, 104, total=104, state="paid")

    def test_own_dish_in_cash_with_a_tip(self):
        self.pay_dish("Truffle Pasta", provider="cash", tip_amount=6)
        result = self.take_cash(self.meal)
        self.assertEqual(money(result["remaining_amount"]), 60)
        self.assertOrder(self.meal, 46, total=106, state="partially_paid")

    def test_a_paid_dish_cannot_be_paid_again(self):
        payment = self.pay_dish("Truffle Pasta")
        dish = payment.allocations.get().bill_item_id
        self.pay(payment)
        response = self.guest.post(f"/api/customer/create-checkout-session/{self.meal.pk}/", {
            "split_type": "my_items", "selected_items": [{"bill_item_id": dish, "quantity": 1}],
        }, format="json")
        self.assertEqual(response.status_code, 400)


class WholeBillTests(CheckoutTestCase):
    def test_the_previous_partys_unpaid_order_is_left_alone(self):
        earlier = GuestSession.objects.create(device=self.table, session_token="earlier", is_active=False)
        old = self.order(100, session=earlier)
        Order.objects.filter(pk=old.pk).update(created_time=timezone.now() - timedelta(hours=3))
        mine, also_mine = self.order(40), self.order(60)
        self.pay(self.checkout())
        self.assertEqual(self.charged, [money(100)])
        self.assertOrder(old, 0)
        for order in (mine, also_mine):
            self.assertOrder(order, order.total_price, state="paid")

    def test_guests_who_pay_first_can_follow_their_food(self):
        BrandConfig.objects.update_or_create(restaurant=self.restaurant, defaults={"pay_before_order": True})
        order = self.order(100, status="awaiting_payment")
        self.checkout(provider="cash")
        self.take_cash(order)
        self.assertOrder(order, 100, state="paid", status="pending")

        rows = self.guest.get("/api/customer/uncomplete/orders/?include_settled=1").data["results"]
        self.assertEqual([(row["id"], row["visit_open"]) for row in rows], [(order.pk, True)])

        order.status = "delivered"
        order.save()
        dessert = self.order(30, status="delivered")
        self.checkout(provider="cash")
        self.take_cash(dessert)
        self.session.refresh_from_db()
        self.assertFalse(self.session.is_active)

    def test_paying_everything_closes_the_visit(self):
        self.order(100)
        self.pay(self.checkout())
        self.session.refresh_from_db()
        self.assertFalse(self.session.is_active)

    def test_nothing_to_pay(self):
        self.assertEqual(self.guest.post(BULK, {}, format="json").status_code, 400)
        self.assertEqual(APIClient().post(BULK, {}, format="json").status_code, 401)
        stranger = APIClient(headers={"X-Guest-Session-Token": "nobody"})
        self.assertEqual(stranger.post(BULK, {}, format="json").status_code, 403)


class ProviderMessageTests(CheckoutTestCase):
    """Messages that a payment provider sends to the server."""

    def send(self, event_id, transaction_id, status="completed", amount=100, meta=None):
        with patch("payment.adapters.StripeAdapter.verify_webhook", return_value={
            "provider_event_id": event_id, "transaction_id": transaction_id, "status": status,
            "amount": amount, "meta": meta or {},
        }):
            return APIClient(raise_request_exception=False).post(
                f"/api/payment-providers/stripe/webhook/{self.gateway.pk}/", {"id": event_id}, format="json",
            )

    def test_confirmed_payment_settles_the_order_once(self):
        order = self.order(100)
        payment = self.checkout()
        self.assertEqual(self.send("evt_1", payment.transaction_id).status_code, 200)
        self.assertOrder(order, 100, state="paid")
        self.send("evt_1", payment.transaction_id)
        self.assertTrue(PaymentProviderEvent.objects.get().replay_detected)
        self.assertOrder(order, 100, state="paid")

    def test_a_message_that_failed_is_processed_when_it_is_sent_again(self):
        order = self.order(100)
        payment = self.checkout()
        with patch.object(PaymentService, "_apply_webhook_result", side_effect=ValidationError("Database busy")):
            self.assertGreaterEqual(self.send("evt_2", payment.transaction_id).status_code, 400)
        self.assertOrder(order, 0)
        self.assertEqual(self.send("evt_2", payment.transaction_id).status_code, 200)
        self.assertOrder(order, 100, state="paid")
        self.assertEqual(PaymentProviderEvent.objects.get(provider_event_id="evt_2").status, "processed")

    def test_an_unknown_transaction_never_settles_another_tables_payment(self):
        order = self.order(100)
        self.checkout()
        self.send("evt_3", "cs_unknown", meta={"guest_session_id": self.session.pk + 999})
        self.assertOrder(order, 0)

    def test_a_failed_payment_leaves_the_order_unpaid(self):
        order = self.order(100)
        payment = self.checkout()
        self.send("evt_4", payment.transaction_id, status="failed")
        payment.refresh_from_db()
        self.assertEqual(payment.status, "failed")
        self.assertOrder(order, 0)

    def test_an_amount_below_the_bill_is_refused(self):
        order = self.order(100)
        payment = self.checkout()
        self.assertGreaterEqual(self.send("evt_5", payment.transaction_id, amount=1).status_code, 400)
        self.assertOrder(order, 0)


class CashCollectionTests(CheckoutTestCase):
    def test_every_floor_role_can_record_collected_cash(self):
        for role in ("owner", "manager", "staff"):
            with self.subTest(role=role):
                order = self.order(100, session=GuestSession.objects.create(device=self.table, session_token=role))
                self.cashier.force_authenticate(self.demo.owner if role == "owner" else self.demo.team[role])
                self.take_cash(order)
                self.assertOrder(order, 100, state="paid")
