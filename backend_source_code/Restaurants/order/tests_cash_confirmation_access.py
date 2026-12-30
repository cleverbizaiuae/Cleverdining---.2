"""Cash can only be confirmed by people who work at the order's restaurant."""
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from device.models import Device
from order.models import Order
from payment.models import Payment
from restaurant.models import Restaurant


class CashConfirmationAccessTests(TestCase):
    def setUp(self):
        self.restaurant, self.order = self.make_restaurant("first")
        self.other_restaurant, self.other_order = self.make_restaurant("second")
        self.client = APIClient()

    def make_user(self, name, role):
        return User.objects.create_user(
            email=f"cash-access-{name}@example.com",
            username=f"Cash Access {name}",
            password="test-password",
            role=role,
        )

    def make_restaurant(self, name):
        owner = self.make_user(f"{name}-owner", "owner")
        restaurant = Restaurant.objects.create(
            resturent_name=f"Cash Access {name}",
            location="Dubai",
            phone_number=f"+97150001{owner.id:04d}",
            owner=owner,
        )
        with patch("device.models.Device.generate_qr_code"):
            device = Device.objects.create(table_name="Table 1", user=owner, restaurant=restaurant)
        order = Order.objects.create(
            restaurant=restaurant,
            device=device,
            status="awaiting_cash",
            payment_status="pending_cash",
            total_price="42.00",
        )
        return restaurant, order

    def confirm(self, user, order):
        self.client.force_authenticate(user)
        return self.client.patch(f"/owners/orders/confirm-cash/{order.id}/")

    def staff(self, name, action="accepted"):
        user = self.make_user(name, "staff")
        ChefStaff.objects.create(restaurant=self.restaurant, user=user, action=action)
        return user

    def assert_untouched(self, order):
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending_cash")
        self.assertFalse(Payment.objects.filter(order=order).exists())

    def assert_member_can_confirm(self, action):
        response = self.confirm(self.staff("member", action), self.order)
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "paid")

    def test_accepted_staff_can_confirm_their_own_restaurants_order(self):
        self.assert_member_can_confirm("accepted")

    def test_active_staff_can_confirm_their_own_restaurants_order(self):
        self.assert_member_can_confirm("active")

    def test_staff_cannot_confirm_another_restaurants_order(self):
        response = self.confirm(self.staff("outsider"), self.other_order)
        self.assertEqual(response.status_code, 404)
        self.assert_untouched(self.other_order)

    def test_staff_without_a_working_role_cannot_confirm(self):
        for action in ("pending", "hold"):
            with self.subTest(action=action):
                response = self.confirm(self.staff(f"role-{action}", action), self.order)
                self.assertEqual(response.status_code, 404)
                self.assert_untouched(self.order)

    def test_owner_cannot_confirm_another_owners_order(self):
        response = self.confirm(self.restaurant.owner, self.other_order)
        self.assertEqual(response.status_code, 404)
        self.assert_untouched(self.other_order)
