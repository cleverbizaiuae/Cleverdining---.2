"""Live updates: who can listen to what, and that events reach the right screens."""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken

from core.demo_restaurant import build_restaurant
from device.models import GuestSession
from message.middleware import JWTAuthMiddleware
from message.models import CallSession, ChatMessage
from message.routing import websocket_urlpatterns

application = JWTAuthMiddleware(URLRouter(websocket_urlpatterns))


# The background menu job would lock the shared test database.
@override_settings(UPSELL_WARM_ON_MENU_CHANGE=False)
class LiveUpdateTests(TransactionTestCase):
    def setUp(self):
        self.demo = build_restaurant("bistro")
        self.rival = build_restaurant("rival", phone="+971500100002")
        self.other_guest = GuestSession.objects.create(device=self.demo.tables[1], session_token="other-table")
        self.guest = self.demo.session.session_token
        self.staff = {role: str(AccessToken.for_user(user)) for role, user in self.demo.team.items()}
        self.stranger = str(AccessToken.for_user(self.rival.owner))
        self.live = f"/ws/alldatalive/{self.demo.restaurant.pk}/"
        self.chat = f"/ws/chat/restaurant/{self.demo.restaurant.pk}/"
        self.table = f"/ws/order/{self.demo.tables[0].pk}/"

    async def connect(self, path, token):
        socket = WebsocketCommunicator(application, f"{path}?token={token}" if token else path)
        connected, _ = await socket.connect()
        return socket if connected else None

    async def heard(self, socket):
        return None if await socket.receive_nothing(0.05, 0.01) else await socket.receive_json_from()

    async def send(self, group, **event):
        await get_channel_layer().group_send(group, event)

    @async_to_sync
    async def test_only_the_team_and_its_own_guests_can_listen(self):
        allowed = {
            self.live: [*self.staff.values(), self.guest],
            self.chat: [self.staff["owner"], self.staff["manager"], self.staff["staff"], self.guest],
            self.table: [*self.staff.values(), self.guest],
        }
        for path, tokens in allowed.items():
            for token in tokens:
                socket = await self.connect(path, token)
                self.assertIsNotNone(socket, f"{path} refused a member of the restaurant")
                await socket.disconnect()
            for token in (None, "guest_token", "not-a-token", self.stranger, self.rival.session.session_token):
                self.assertIsNone(await self.connect(path, token), f"{path} accepted {token}")
        self.assertIsNone(await self.connect(self.table, "other-table"))

    @async_to_sync
    async def test_unknown_and_payment_events_keep_the_dashboard_connected(self):
        group = f"restaurant_{self.demo.restaurant.pk}"
        dashboard = await self.connect(self.live, self.staff["manager"])
        await self.send(group, type="something_new")
        await self.send(group, type="payment_update", event="payment:created", payment={"id": 7})
        self.assertEqual(await self.heard(dashboard), {"type": "payment:created", "payment": {"id": 7}})
        await self.send(group, type="order_created", order={"id": 8})
        self.assertEqual((await self.heard(dashboard))["order"], {"id": 8})
        await self.send(group, type="subcategory_created", category={"id": 9})
        self.assertEqual((await self.heard(dashboard))["type"], "category_created")
        await dashboard.disconnect()

    @async_to_sync
    async def test_guests_hear_the_menu_and_only_their_own_orders(self):
        group = f"restaurant_{self.demo.restaurant.pk}"
        guest = await self.connect(self.live, self.guest)
        await self.send(group, type="item_updated", item={"id": 1})
        self.assertEqual((await self.heard(guest))["type"], "item_updated")
        for event in (
            {"type": "order_created", "order": {"id": 5, "guest_session_id": self.other_guest.pk}},
            {"type": "reservation_created", "reservation": {"cell_number": "0501112222"}},
            {"type": "payment_update", "payment": {"id": 3}},
            {"type": "review_created", "review": {"id": 4}},
        ):
            await self.send(group, **event)
            self.assertIsNone(await self.heard(guest), event["type"])
        await guest.disconnect()

    @async_to_sync
    async def test_chat_goes_to_the_restaurant_and_one_table(self):
        waiter = await self.connect(self.chat, self.staff["staff"])
        guest = await self.connect(self.chat, self.guest)
        neighbour = await self.connect(self.chat, "other-table")

        await guest.send_json_to({"message": "Some water please"})
        self.assertEqual((await self.heard(waiter))["message"], "Some water please")
        self.assertEqual((await self.heard(guest))["sender"], "Table 1")
        self.assertIsNone(await self.heard(neighbour))

        await waiter.send_json_to({"message": "On my way", "guest_session_id": self.demo.session.pk})
        self.assertEqual((await self.heard(guest))["message"], "On my way")
        self.assertIsNone(await self.heard(neighbour))
        self.assertEqual((await self.heard(waiter))["message"], "On my way")

        await waiter.send_json_to({"message": "Hello?", "guest_session_id": self.rival.session.pk})
        self.assertIn("error", await self.heard(waiter))
        for socket in (waiter, guest, neighbour):
            await socket.disconnect()
        self.assertEqual(await ChatMessage.objects.filter(message__in=["Some water please", "On my way"]).acount(), 2)
        self.assertFalse(await ChatMessage.objects.filter(message="Hello?").aexists())

    @async_to_sync
    async def test_closing_or_cancelling_reaches_only_that_table(self):
        group = f"restaurant_chat_{self.demo.restaurant.pk}"
        guest = await self.connect(self.chat, self.guest)
        neighbour = await self.connect(self.chat, "other-table")
        target = {"guest_session_id": self.demo.session.pk, "device_id": self.demo.tables[0].pk}
        for kind in ("session_closed", "order_cancelled", "chat_cleared"):
            await self.send(group, type=kind, order_id=1, **target)
            self.assertEqual((await self.heard(guest))["type"], kind)
            self.assertIsNone(await self.heard(neighbour), kind)
        await guest.disconnect()
        await neighbour.disconnect()

    @async_to_sync
    async def test_order_tracking_events(self):
        guest = await self.connect(self.table, self.guest)
        group = f"session_{self.demo.session.pk}"
        for event, expected in (
            ({"type": "order_status_update", "order_id": 1, "status": "served"}, "order_status_update"),
            ({"type": "order_updated", "order": {}}, "order_updated"),
            ({"type": "payment_status_update", "payment_status": "pending_cash"}, "payment_status_update"),
            ({"type": "payment_completed", "order_id": 1, "status": "paid"}, "payment_status_update"),
            ({"type": "session_closed"}, "session_closed"),
        ):
            await self.send(group, **event)
            self.assertEqual((await self.heard(guest))["type"], expected)
        await guest.disconnect()

    @async_to_sync
    async def test_table_calls(self):
        path = f"/ws/call/{self.demo.tables[0].pk}/"
        self.assertIsNone(await self.connect(path, self.stranger))
        self.assertIsNone(await self.connect(path, None))
        caller = await self.connect(path, self.staff["owner"])
        await caller.send_to(text_data="not json")
        self.assertEqual(await self.heard(caller), {"error": "Invalid JSON"})
        await caller.send_json_to({"action": "dance"})
        self.assertEqual(await self.heard(caller), {"error": "Invalid action"})
        await caller.send_json_to({"action": "start_call"})
        self.assertIn("error", await self.heard(caller))
        await caller.send_json_to({
            "action": "start_call", "receiver_id": self.demo.team["staff"].pk, "device_id": self.demo.tables[0].pk,
        })
        ringing = await self.heard(caller)
        self.assertEqual(ringing["action"], "incoming_call")
        await caller.send_json_to({"action": "accept_call", "call_id": ringing["call_id"]})
        self.assertEqual((await self.heard(caller))["action"], "call_accepted")
        await caller.send_json_to({"action": "end_call", "call_id": ringing["call_id"]})
        self.assertEqual((await self.heard(caller))["action"], "call_ended")
        await caller.disconnect()
        self.assertFalse(await CallSession.objects.filter(is_active=True).aexists())
        calls = await self.connect(f"/ws/calls/{self.demo.restaurant.pk}/", self.staff["owner"])
        self.assertIsNotNone(calls)
        await calls.disconnect()
