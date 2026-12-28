"""Business data needs a sign-in, and each restaurant sees only its own."""
import os
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import ChefStaff, PasswordResetOTP, User
from customer.models import Customer, CustomerRestaurantLink, GameScore, Lead, LoyaltyTransaction
from device.models import Device, GuestSession
from message.models import ChatMessage, TableMessage
from order.models import Order
from restaurant.models import Restaurant


def client_for(user=None):
    client = APIClient()
    if user:
        client.force_authenticate(user)
    return client


class AccessFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name, role, **extra):
            return User.objects.create_user(
                username=name, email=f"{name}@access.test", password="a-long-test-password", role=role, **extra
            )

        cls.admin = user("platform", "admin", is_staff=True, is_superuser=True)
        cls.owner, cls.rival = user("owner", "owner"), user("rival", "owner")
        cls.manager, cls.waiter = user("manager", "manager"), user("waiter", "staff")
        cls.guest_account = user("diner", "customer")
        cls.mine = Restaurant.objects.create(owner=cls.owner, resturent_name="Mine", phone_number="+971500000001")
        cls.other = Restaurant.objects.create(owner=cls.rival, resturent_name="Other", phone_number="+971500000002")
        for account in (cls.manager, cls.waiter):
            ChefStaff.objects.create(restaurant=cls.mine, user=account, action="accepted")
        with patch.object(Device, "generate_qr_code"):
            cls.table = Device.objects.create(
                restaurant=cls.mine, user=cls.owner, table_name="Table 1", table_number="1")
        cls.customer = Customer.objects.create(
            phone="+971500000003", name="Regular", restaurant=cls.mine, loyalty_points=100)
        CustomerRestaurantLink.objects.create(customer=cls.customer, restaurant=cls.mine, restaurant_name="Mine")
        LoyaltyTransaction.objects.create(customer=cls.customer, restaurant=cls.mine, points=100, type="earn_order")
        GameScore.objects.create(player_name="Regular", phone=cls.customer.phone, restaurant=cls.mine, score=5)
        cls.lead = Lead.objects.create(name="Lead", phone="+971500000004", restaurant=cls.mine)
        cls.alert = TableMessage.objects.create(
            restaurant=cls.mine, device=cls.table, table_name="Table 1", type="assistance", status="pending")
        cls.session = GuestSession.objects.create(device=cls.table, session_token="access-guest")
        ChatMessage.objects.create(
            sender=cls.guest_account, receiver=cls.owner, restaurant=cls.mine, device=cls.table,
            message="Extra napkins please", is_from_device=True, room_name="access")
        Order.objects.create(
            restaurant=cls.mine, device=cls.table, status="completed", payment_status="paid", total_price="20.00")

    def paths(self):
        return {
            "crm": "/api/crm/customers",
            "customer": f"/api/crm/customers/{self.customer.pk}",
            "loyalty": f"/api/loyalty/{self.customer.pk}",
            "leaderboard": "/api/game/leaderboard",
            "leads": f"/api/leads/{self.mine.pk}",
            "stats": f"/api/daily-stats?restaurantId={self.mine.pk}",
            "sales": f"/api/analytics/sales?restaurantId={self.mine.pk}",
            "alerts": f"/api/table-messages?restaurant_id={self.mine.pk}",
            "alert": f"/api/table-messages/{self.alert.pk}",
        }


class AnonymousAccessTests(AccessFixture):
    def test_the_super_admin_reset_page_is_gone(self):
        self.assertEqual(client_for().get("/create-admin-fix/").status_code, 404)

    def test_business_data_needs_a_sign_in(self):
        paths = {**self.paths(), "platform crm": "/api/super/crm/customers", "integrations": "/api/integrations"}
        for name, path in paths.items():
            with self.subTest(name):
                self.assertEqual(client_for().get(path).status_code, 401)
        client = client_for()
        writes = [
            client.post("/api/loyalty/redeem", {"phone": self.customer.phone, "points": 10}, format="json"),
            client.patch(f"/api/leads/{self.lead.pk}", {"notes": "x"}, format="json"),
            client.delete(f"/api/table-messages/{self.alert.pk}"),
            client.post("/api/integrations", {"name": "x"}, format="json"),
            client.post("/api/ensure-location-metrics"),
        ]
        self.assertEqual({response.status_code for response in writes}, {401})
        self.assertTrue(TableMessage.objects.filter(pk=self.alert.pk).exists())

    def test_guest_actions_still_work_and_reveal_no_profile(self):
        client = client_for()
        message = {"deviceId": self.table.pk, "type": "chat", "message": "Hello"}
        self.assertEqual(client.post("/api/table-messages", message, format="json").status_code, 403)
        # A stale account token on the phone must not stop a guest.
        client.credentials(HTTP_X_GUEST_SESSION_TOKEN="access-guest", HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual(client.post("/api/table-messages", message, format="json").status_code, 201)
        GuestSession.objects.filter(pk=self.session.pk).update(
            contact={"name": "Regular", "phone": self.customer.phone, "consent": True})
        order = Order.objects.create(
            restaurant=self.mine, device=self.table, guest_session=self.session, status="served",
            payment_status="paid", amount_paid="20.00", total_price="20.00")
        earned = client.post("/api/loyalty/earn", {"orderId": order.pk}, format="json")
        self.assertEqual(earned.status_code, 200, earned.data)
        self.assertNotIn("customer", earned.json())

    def test_chat_history_needs_the_table_session_or_the_team(self):
        path = f"/message/chat/?device_id={self.table.pk}&restaurant_id={self.mine.pk}"
        self.assertEqual(client_for().get(path).json(), [])
        self.assertEqual(client_for(self.rival).get(path).json(), [])
        self.assertEqual(len(client_for(self.waiter).get(path).json()), 1)
        guest = client_for()
        guest.credentials(HTTP_X_GUEST_SESSION_TOKEN="access-guest", HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual(len(guest.get(path).json()), 1)
        # An expired dashboard token must say so, or the dashboard cannot refresh it.
        stale = client_for()
        stale.credentials(HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual(stale.get(path).status_code, 401)

    def test_voice_assistant_feed_hides_who_booked(self):
        from django.utils import timezone
        from device.models import Reservation
        Reservation.objects.create(
            customer_name="Private Person", guest_no=2, cell_number="+971500000005", email="private@access.test",
            device=self.table, restaurant=self.mine, reservation_time=timezone.now(), status="confirmed")
        response = client_for().get(f"/vapi/restaurants/full-data/{self.mine.phone_number}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["restaurant"]["reservations"]), 1)
        for private in ("Private Person", "+971500000005", "private@access.test"):
            self.assertNotIn(private, response.content.decode())


class RestaurantScopeTests(AccessFixture):
    def test_owner_and_manager_keep_their_data(self):
        for user in (self.owner, self.manager, self.admin):
            client = client_for(user)
            for name, path in self.paths().items():
                with self.subTest(user=user.username, path=name):
                    self.assertEqual(client.get(path).status_code, 200)
            self.assertEqual(len(client.get("/api/crm/customers").json()), 1)
            self.assertEqual(len(client.get("/api/game/leaderboard").json()), 1)
            self.assertEqual(len(client.get(f"/api/leads/{self.mine.pk}").json()["leads"]), 1)
            self.assertEqual(client.get(self.paths()["stats"]).json()["totalRevenue"], 20.0)
            self.assertEqual(client.get(self.paths()["stats"]).json()["activeStaff"], 2)
            self.assertEqual(len(client.get(self.paths()["customer"]).json()["loyaltyTransactions"]), 1)

    def test_another_owner_sees_and_changes_nothing(self):
        client, paths = client_for(self.rival), self.paths()
        self.assertEqual(client.get(paths["crm"]).json(), [])
        self.assertEqual(client.get(paths["leaderboard"]).json(), [])
        self.assertEqual(client.get(paths["alerts"]).json(), [])
        self.assertEqual(client.get(paths["leads"]).json()["leads"], [])
        self.assertEqual(client.get(paths["stats"]).json()["totalOrders"], 0)
        self.assertEqual(client.get(paths["sales"]).json()["orders"], [])
        for name in ("customer", "loyalty", "alert"):
            self.assertEqual(client.get(paths[name]).status_code, 404)
        self.assertEqual(client.patch(f"/api/leads/{self.lead.pk}", {"notes": "x"}, format="json").status_code, 404)
        self.assertEqual(client.post(
            "/api/loyalty/redeem", {"requestId": str(uuid4()), "customerId": self.customer.pk, "points": 10,
                                    "description": "Reward"}, format="json").status_code, 404)
        client.delete(f"/api/table-messages/{self.alert.pk}")
        self.assertTrue(TableMessage.objects.filter(pk=self.alert.pk).exists())

    def test_waiter_handles_alerts_but_not_customer_records(self):
        client, paths = client_for(self.waiter), self.paths()
        self.assertEqual(len(client.get(paths["alerts"]).json()), 1)
        self.assertEqual(client.patch(paths["alert"], {"status": "resolved"}, format="json").json()["updated"], 1)
        for name in ("crm", "customer", "leads", "stats", "leaderboard"):
            self.assertEqual(client.get(paths[name]).status_code, 403)

    def test_platform_pages_are_for_super_admins(self):
        for path in ("/api/super/crm/customers", "/api/integrations"):
            self.assertEqual(client_for(self.owner).get(path).status_code, 403)
            self.assertEqual(client_for(self.admin).get(path).status_code, 200)

    def test_an_account_cannot_change_its_own_role(self):
        response = client_for(self.guest_account).put("/profile/", {"role": "admin"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.guest_account.refresh_from_db()
        self.assertEqual(self.guest_account.role, "customer")


class SuperAdminSignInTests(AccessFixture):
    def sign_in(self, email, password):
        return client_for().post("/superadmin/login/", {"email": email, "password": password}, format="json")

    def secure(self, **environment):
        out = StringIO()
        with patch.dict(os.environ, environment):
            for name in {"SUPER_ADMIN_EMAIL", "SUPER_ADMIN_PASSWORD"} - set(environment):
                os.environ.pop(name, None)
            call_command("secure_super_admin", stdout=out, stderr=out)
        self.admin.refresh_from_db()
        return out.getvalue()

    def test_only_super_admins_get_in(self):
        self.assertEqual(self.sign_in(self.admin.email, "a-long-test-password").status_code, 200)
        self.assertEqual(self.sign_in(self.admin.email, "wrong").status_code, 401)
        self.assertEqual(self.sign_in(self.owner.email, "a-long-test-password").status_code, 403)

    def test_published_password_is_closed_until_a_new_one_is_supplied(self):
        self.admin.set_password("password123")
        self.admin.save()
        self.secure()
        self.assertEqual(self.sign_in(self.admin.email, "password123").status_code, 401)
        self.assertFalse(self.admin.has_usable_password())
        output = self.secure(SUPER_ADMIN_EMAIL=self.admin.email, SUPER_ADMIN_PASSWORD="fresh-secret-value")
        self.assertNotIn("fresh-secret-value", output)
        self.assertEqual(self.sign_in(self.admin.email, "fresh-secret-value").status_code, 200)

    def test_a_chosen_password_is_never_overwritten(self):
        self.secure(SUPER_ADMIN_EMAIL=self.admin.email, SUPER_ADMIN_PASSWORD="fresh-secret-value")
        self.assertTrue(self.admin.check_password("a-long-test-password"))

    def test_weak_or_misdirected_settings_change_nothing(self):
        self.secure(SUPER_ADMIN_EMAIL="new@access.test", SUPER_ADMIN_PASSWORD="short")
        self.assertFalse(User.objects.filter(email="new@access.test").exists())
        self.secure(SUPER_ADMIN_EMAIL=self.owner.email, SUPER_ADMIN_PASSWORD="fresh-secret-value")
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.is_superuser)

    def test_guessable_code_cannot_reset_a_super_admin(self):
        client = client_for()
        self.assertEqual(client.post("/send-otp/", {"email": self.admin.email}, format="json").status_code, 404)
        code = PasswordResetOTP.objects.create(user=self.admin)
        self.assertEqual(client.post(
            "/verify-otp/", {"email": self.admin.email, "otp": code.otp}, format="json").status_code, 400)
