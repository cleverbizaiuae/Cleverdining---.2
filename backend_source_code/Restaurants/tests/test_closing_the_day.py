"""The takings a manager sees while the day runs and after closing it."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from core.demo_restaurant import build_restaurant
from order.models import Order
from restaurant.models import BusinessDay

DAYS = "/owners/business-days/"


class ClosingTheDayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("bistro", with_history=False)
        cls.rival = build_restaurant("rival", "+971500200002", with_history=False)

    def order(self, demo, total, status, payment_status):
        return Order.objects.create(
            restaurant=demo.restaurant, device=demo.tables[0], business_day=demo.day,
            total_price=total, status=status, payment_status=payment_status,
        )

    def test_only_paid_orders_that_were_not_cancelled_count(self):
        self.order(self.demo, 40, "completed", "paid")
        self.order(self.demo, 60, "delivered", "paid")
        self.order(self.demo, 500, "cancelled", "paid")
        self.order(self.rival, 900, "completed", "paid")
        manager = APIClient()
        manager.force_authenticate(self.demo.owner)

        self.assertEqual(Decimal(manager.get(f"{DAYS}current/").json()["revenue_so_far"]), 100)
        closed = manager.post(f"{DAYS}close_day/")
        self.assertEqual(closed.status_code, 200, closed.data)
        day = BusinessDay.objects.get(pk=self.demo.day.pk)
        self.assertFalse(day.is_active)
        self.assertEqual((day.total_revenue, day.total_orders), (100, 2))
        self.assertTrue(BusinessDay.objects.get(pk=self.rival.day.pk).is_active)
