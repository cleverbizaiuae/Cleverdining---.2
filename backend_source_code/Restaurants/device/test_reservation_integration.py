from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from customer.models import WhatsAppConversation
from device.models import Device, Reservation
from device.reservation_services import (
    ReservationCapacityError,
    ReservationConflictError,
    create_reservation_for_device,
)
from integrations.whatsapp_360dialog import handle_360dialog_webhook
from restaurant.models import Restaurant


class ReservationServiceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="reservation-owner@example.com",
            username="reservation-owner",
            password="test-password",
            role="owner",
        )
        self.restaurant = Restaurant.objects.create(
            resturent_name="Reservation Test Restaurant",
            location="Dubai",
            phone_number="+971500001001",
            owner=self.owner,
        )
        with patch("device.models.Device.generate_qr_code"):
            self.device = Device.objects.create(
                table_name="Table 1",
                table_number="1",
                capacity=4,
                user=self.owner,
                restaurant=self.restaurant,
            )
        self.start = timezone.now() + timedelta(days=2)
        self.values = {
            "customer_name": "First Guest",
            "guest_no": 2,
            "cell_number": "+971500001002",
            "source": "dashboard",
            "reservation_time": self.start,
            "end_time": self.start + timedelta(minutes=100),
            "duration_minutes": 90,
            "buffer_minutes": 10,
            "status": "confirmed",
        }

    def test_capacity_overlap_and_idempotency_are_enforced(self):
        reservation, created = create_reservation_for_device(
            self.device.id,
            self.values,
            idempotency_key="dashboard:booking-1",
        )
        duplicate, duplicate_created = create_reservation_for_device(
            self.device.id,
            self.values,
            idempotency_key="dashboard:booking-1",
        )

        self.assertTrue(created)
        self.assertFalse(duplicate_created)
        self.assertEqual(duplicate.id, reservation.id)

        conflicting = {
            **self.values,
            "customer_name": "Second Guest",
            "reservation_time": self.start + timedelta(minutes=15),
            "end_time": self.start + timedelta(minutes=75),
        }
        with self.assertRaises(ReservationConflictError):
            create_reservation_for_device(self.device.id, conflicting)

        oversized = {
            **self.values,
            "customer_name": "Large Party",
            "guest_no": 5,
            "reservation_time": self.start + timedelta(days=1),
            "end_time": self.start + timedelta(days=1, minutes=100),
        }
        with self.assertRaises(ReservationCapacityError):
            create_reservation_for_device(self.device.id, oversized)

    def test_legacy_terminal_status_does_not_block_table(self):
        Reservation.objects.create(
            **{
                **self.values,
                "status": "completed",
                "device": self.device,
                "restaurant": self.restaurant,
            }
        )
        replacement, created = create_reservation_for_device(
            self.device.id,
            {**self.values, "customer_name": "Replacement Guest"},
        )

        self.assertTrue(created)
        self.assertEqual(replacement.customer_name, "Replacement Guest")


    def test_dashboard_reservation_lifecycle_readback(self):
        reservation, _ = create_reservation_for_device(self.device.pk, self.values)
        with patch("device.models.Device.generate_qr_code"):
            second = Device.objects.create(
                restaurant=self.restaurant, user=self.owner, table_name="Table 2", capacity=4,
            )
        client = APIClient()
        client.force_authenticate(self.owner)
        path = f"/owners/reservations/{reservation.pk}/"
        for operation, values, expected in (
            ("confirm", {}, "confirmed"),
            ("mark-seated", {}, "seated"),
            ("move-table", {"tableId": second.pk}, "seated"),
            ("extend", {"minutes": 15}, "extended"),
            ("cancel", {"reason": "Synthetic cancellation"}, "cancelled"),
        ):
            response = client.post(f"{path}{operation}/", values, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.json()["status"], expected)
        reservation.refresh_from_db()
        self.assertEqual(reservation.device_id, second.pk)
        self.assertEqual(reservation.extension_minutes, 15)
        self.assertEqual(reservation.status_reason, "Synthetic cancellation")


class Dialog360ReservationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="whatsapp-owner@example.com",
            username="whatsapp-owner",
            password="test-password",
            role="owner",
        )
        self.restaurant = Restaurant.objects.create(
            resturent_name="WhatsApp Test Restaurant",
            location="Dubai",
            phone_number="+971500001101",
            owner=self.owner,
            whatsapp_enabled=True,
            whatsapp_chatbot_enabled=True,
            whatsapp_provider="360dialog",
            whatsapp_phone_number_id="phone-number-1",
            whatsapp_business_display_number="+971500001101",
            whatsapp_access_token="secret-api-key",
        )
        with patch("device.models.Device.generate_qr_code"):
            self.device = Device.objects.create(
                table_name="Table 4",
                table_number="4",
                capacity=4,
                user=self.owner,
                restaurant=self.restaurant,
            )
        self.client = APIClient()
        self.sender = "971500001102"

    def _message(self, text, message_id):
        return {
            "metadata": {
                "phone_number_id": self.restaurant.whatsapp_phone_number_id,
                "display_phone_number": self.restaurant.whatsapp_business_display_number,
            },
            "contacts": [{"wa_id": self.sender, "profile": {"name": "Test Guest"}}],
            "messages": [{
                "from": self.sender,
                "id": message_id,
                "type": "text",
                "text": {"body": text},
            }],
        }

    @patch("integrations.views.configure_360dialog_webhook")
    def test_dashboard_save_registers_webhook_without_exposing_api_key(self, configure):
        self.client.force_authenticate(self.owner)
        response = self.client.patch(
            "/owners/whatsapp/360dialog-settings/",
            {
                "enabled": True,
                "chatbotEnabled": True,
                "provider": "360dialog",
                "phoneNumberId": "phone-number-1",
                "displayNumber": "+971500001101",
                "apiKey": "replacement-api-key",
                "registerWebhook": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["configured"])
        self.assertTrue(response.json()["webhookRegistered"])
        self.assertNotIn("apiKey", response.json())
        configure.assert_called_once_with(
            "replacement-api-key",
            "http://testserver/api/integrations/360dialog/webhook/",
        )
        self.restaurant.refresh_from_db()
        self.assertEqual(
            self.restaurant.whatsapp_webhook_callback_url,
            "http://testserver/api/integrations/360dialog/webhook/",
        )

    @patch("integrations.whatsapp_360dialog.send_360dialog_text", return_value=True)
    def test_whatsapp_conversation_creates_confirmed_reservation(self, _send):
        messages = [
            ("hi", "wamid.1"),
            ("tomorrow", "wamid.2"),
            ("7:30pm", "wamid.3"),
            ("2", "wamid.4"),
            ("Pranay", "wamid.5"),
            ("none", "wamid.6"),
            ("yes", "wamid.7"),
        ]
        result = None
        for text, message_id in messages:
            result = handle_360dialog_webhook(self._message(text, message_id))

        self.assertEqual(result["action"], "reservation_created")
        reservation = Reservation.objects.get(pk=result["reservation_id"])
        self.assertEqual(reservation.restaurant, self.restaurant)
        self.assertEqual(reservation.device, self.device)
        self.assertEqual(reservation.source, "whatsapp")
        self.assertEqual(reservation.status, "confirmed")
        self.assertEqual(reservation.guest_no, 2)
        self.assertEqual(reservation.idempotency_key, f"360dialog:{self.restaurant.id}:wamid.7")
        conversation = WhatsAppConversation.objects.get(
            restaurant=self.restaurant,
            phone=self.sender,
            provider="360dialog",
        )
        self.assertEqual(conversation.state, "completed")
