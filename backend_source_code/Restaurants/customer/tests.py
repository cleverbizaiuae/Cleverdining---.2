from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from device.models import Device, GuestSession
from message.models import TableMessage
from restaurant.models import Restaurant


class TableMessageQueueTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="waiter-queue-owner@example.com",
            username="Waiter Queue Owner",
            password="test-password",
            role="owner",
        )
        self.restaurant = Restaurant.objects.create(
            resturent_name="Waiter Queue Restaurant",
            location="Dubai",
            phone_number="+971500008888",
            owner=self.owner,
        )
        self.devices = [
            Device.objects.create(
                table_name=f"Table {index}",
                table_number=str(index),
                user=self.owner,
                restaurant=self.restaurant,
            )
            for index in range(1, 6)
        ]
        self.client = APIClient()
        self.guests = [GuestSession.objects.create(device=device, session_token=f'test-guest-{device.pk}') for device in self.devices]

    def request_waiter(self, index):
        device = self.devices[index - 1]
        return self.client.post(
            "/api/table-messages",
            {
                "deviceId": device.id,
                "restaurantId": self.restaurant.id,
                "tableNumber": index,
                "tableName": device.table_name,
                "type": "assistance",
                "message": f"{device.table_name} is requesting assistance.",
                "status": "pending",
            },
            format="json",
            HTTP_X_GUEST_SESSION_TOKEN=self.guests[index - 1].session_token,
        )

    def test_settlement_frees_waiter_slot_and_allows_next_visit(self):
        from order.models import Order
        from payment.services import PaymentService
        for index in range(1, 5):
            self.request_waiter(index)
        order = Order.objects.create(restaurant=self.restaurant, device=self.devices[0], guest_session=self.guests[0],
                                     total_price=20, amount_paid=20, payment_status='paid')
        PaymentService._close_session_and_clear_chat_if_settled(order)
        self.assertEqual(TableMessage.objects.get(device=self.devices[0]).status, 'resolved')
        self.assertEqual(TableMessage.objects.get(device=self.devices[3]).status, 'pending')
        self.guests[0] = GuestSession.objects.create(device=self.devices[0], session_token='next-visit')
        self.assertEqual(self.request_waiter(1).status_code, 201)

    def test_fourth_request_is_queued_and_duplicate_is_rejected(self):
        for index in range(1, 4):
            response = self.request_waiter(index)
            self.assertEqual(response.status_code, 201, response.json())
            self.assertFalse(response.json()["queued"])

        queued_response = self.request_waiter(4)
        self.assertEqual(queued_response.status_code, 201, queued_response.json())
        self.assertTrue(queued_response.json()["queued"])
        self.assertEqual(queued_response.json()["status"], "queued")

        duplicate_response = self.request_waiter(4)
        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(duplicate_response.json()["error"], "already_requested")
        self.assertEqual(duplicate_response.json()["status"], "queued")

    def test_resolving_request_promotes_oldest_queued_request(self):
        for index in range(1, 6):
            self.request_waiter(index)

        first = TableMessage.objects.get(device=self.devices[0])
        fourth = TableMessage.objects.get(device=self.devices[3])
        fifth = TableMessage.objects.get(device=self.devices[4])
        self.assertEqual(fourth.status, "queued")
        self.assertEqual(fifth.status, "queued")

        self.client.force_authenticate(self.owner)
        response = self.client.patch(
            f"/api/table-messages/{first.id}",
            {"status": "resolved"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.json())
        first.refresh_from_db()
        fourth.refresh_from_db()
        fifth.refresh_from_db()
        self.assertEqual(first.status, "resolved")
        self.assertEqual(fourth.status, "pending")
        self.assertEqual(fifth.status, "queued")

    def test_message_history_requires_an_authorized_service_user(self):
        self.request_waiter(1)

        anonymous_response = self.client.get("/api/table-messages")
        self.assertEqual(anonymous_response.status_code, 401)

        chef = User.objects.create_user(
            email="message-chef@example.com",
            username="Message Chef",
            password="test-password",
            role="chef",
        )
        ChefStaff.objects.create(restaurant=self.restaurant, user=chef, action="active")
        self.client.force_authenticate(chef)
        chef_response = self.client.get("/api/table-messages")
        self.assertEqual(chef_response.status_code, 403)

        self.client.force_authenticate(self.owner)
        owner_response = self.client.get("/api/table-messages")
        self.assertEqual(owner_response.status_code, 200)
        self.assertEqual(len(owner_response.json()), 1)

    def test_guest_assistance_uses_the_resolved_table(self):
        payload = {"deviceId": self.devices[1].pk, "tableName": "Another table", "type": "assistance"}
        response = self.client.post("/api/table-messages", payload, format="json",
                                    HTTP_X_GUEST_SESSION_TOKEN=self.guests[0].session_token)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(TableMessage.objects.exists())

        payload["deviceId"] = self.devices[0].pk
        response = self.client.post("/api/table-messages", payload, format="json",
                                    HTTP_X_GUEST_SESSION_TOKEN=self.guests[0].session_token)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(TableMessage.objects.get().table_name, self.devices[0].table_name)

# Create your tests here.
