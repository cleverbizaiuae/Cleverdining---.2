"""Open every page of the API as every kind of visitor.

The routes come from the URL configuration, so a new endpoint is covered as soon
as it is added. Each visitor must get an answer, never a crash, and must never
see another restaurant's data.
"""
from unittest.mock import patch

import requests
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

from accounts.models import User
from core.demo_restaurant import build_restaurant
from payment.models import Payment

# Text that only appears in the other restaurant's records.
OTHER = "rival"
# Django's own admin and media files are not part of this API.
SKIPPED_PREFIXES = ("admin/", "media/", "static/")


def every_route():
    found = {}

    def walk(patterns, prefix=""):
        for entry in patterns:
            route = prefix + str(entry.pattern).lstrip("^")
            if route.startswith(SKIPPED_PREFIXES):
                continue
            if isinstance(entry, URLResolver):
                walk(entry.url_patterns, route)
            elif isinstance(entry, URLPattern):
                found[route] = entry
    walk(get_resolver().url_patterns)
    return found


def concrete_paths(demo):
    """Fill in each route's placeholders with the ids of real records."""
    import re

    records = {
        "orders": demo.order.pk, "order": demo.order.pk, "bill-summary": demo.order.pk,
        "items": demo.menu["Truffle Pasta"].pk, "categories": demo.mains.pk, "sub-categories": demo.mains.pk,
        "devices": demo.tables[0].pk, "devicesall": demo.tables[0].pk, "reservations": demo.reservation.pk,
        "restaurants": demo.restaurant.pk, "registered-restaurants": demo.restaurant.pk,
        "locations": demo.restaurant.pk, "customers": demo.customer.pk, "loyalty": demo.customer.pk,
        "leads": demo.lead.pk, "table-messages": demo.table_message.pk, "user-info": demo.owner.pk,
        "business-days": demo.day.pk, "chat": demo.message.pk,
    }
    values = {
        "uuid": demo.tables[0].uuid, "provider": "stripe", "section": "groups", "format": "json",
        "customer_id": demo.customer.pk, "portal": "qr", "gateway_id": 1, "payment_id": 1,
        "restaurant_id": demo.restaurant.pk, "user_id": demo.owner.pk, "order_id": demo.order.pk,
        "session_id": demo.session.pk, "operation": "refund", "action": "x", "key": "1",
    }

    def fill(route):
        # Drop format-suffix duplicates that the REST router adds.
        if "(?P<format>" in route or "<drf_format_suffix" in route:
            return None
        path = "/"
        for part in route.replace("\\Z", "").replace("$", "").replace("^", "").strip("/").split("/"):
            name = re.search(r"<(?:\w+:)?(\w+)>", part)
            if name:
                previous = path.rstrip("/").rsplit("/", 1)[-1]
                part = str(values.get(name[1], records.get(previous, 1)))
            path += part + "/"
        if path == "//":
            return "/"
        return path if route.endswith(("/", "/$", "/\\Z")) or not route else path.rstrip("/")

    return sorted({path for path in map(fill, every_route()) if path})


@override_settings(OPENAI_API_KEY="", STRIPE_SECRET_KEY="", UPSELL_LLM_ENABLED=False)
class EveryEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.demo = build_restaurant("azure", "+971500100001")
        cls.rival = build_restaurant(OTHER, "+971500100002")
        # Figures that no other restaurant could produce by coincidence.
        cls.rival.day.total_revenue = "771234.56"
        cls.rival.day.save()
        Payment.objects.create(
            restaurant=cls.rival.restaurant, device=cls.rival.tables[0], order=cls.rival.reviewed_order,
            provider="cash", amount=60, status="completed", transaction_id="rival-transaction-1",
        )
        cls.admin = User.objects.create(
            username="platform admin", email="admin@platform.test", role="admin", is_staff=True, is_superuser=True,
            password=make_password("synthetic-admin-4821"),
        )
        cls.visitors = {"signed out": None, "customer": User.objects.create(
            username="diner", email="diner@platform.test", role="customer"), "admin": cls.admin, **cls.demo.team}

    def setUp(self):
        cache.clear()
        blocked = patch.object(
            requests.sessions.Session, "request", side_effect=requests.ConnectionError("Network is off in tests")
        )
        blocked.start()
        self.addCleanup(blocked.stop)

    def client_for(self, visitor):
        client = APIClient(raise_request_exception=False)
        if self.visitors[visitor]:
            client.force_authenticate(self.visitors[visitor])
        return client

    def sweep(self, method, demo, body=None):
        for visitor in self.visitors:
            client = self.client_for(visitor)
            for path in concrete_paths(demo):
                kwargs = {} if method == "get" else {"data": body, "format": "json"}
                # Undo each request, so that one page's changes can't affect the next.
                with transaction.atomic():
                    response = getattr(client, method)(path, **kwargs)
                    content = b"" if response.streaming else response.content
                    transaction.set_rollback(True)
                yield visitor, path, response.status_code, content.decode("utf-8", "replace")

    def assert_none(self, problems):
        if problems:
            self.fail(f"{len(problems)} problems:\n" + "\n".join(sorted(problems)))

    def test_opening_any_page_never_crashes(self):
        self.assertGreater(len(concrete_paths(self.demo)), 150)
        self.assert_none([
            f"GET {path} as {visitor}: {status} {text[:160]}"
            for visitor, path, status, text in self.sweep("get", self.demo) if status >= 500
        ])

    def test_sending_an_empty_form_never_crashes(self):
        for method in ("post", "patch"):
            with self.subTest(method=method):
                self.assert_none([
                    f"{method.upper()} {path} as {visitor}: {status} {text[:160]}"
                    for visitor, path, status, text in self.sweep(method, self.demo, {}) if status >= 500
                ])

    def test_nobody_reads_another_restaurants_private_records(self):
        private = (
            f"Secret note for {OTHER}", f"Guest of {OTHER}", f"Customer of {OTHER}", f"Lead of {OTHER}",
            f"Water please {OTHER}", f"@{OTHER}.test", self.rival.session.session_token,
            "771234.56", "rival-transaction-1",
        )
        self.assert_none([
            f"GET {path} as {visitor} shows {secret!r}"
            for visitor, path, status, text in self.sweep("get", self.rival)
            if visitor != "admin" and status < 400
            for secret in private if secret in text
        ])

    def test_signed_out_visitors_see_no_private_records(self):
        client = self.client_for("signed out")
        private = ("Secret note for azure", "Guest of azure", "Customer of azure", "Lead of azure",
                   "Water please azure", "@azure.test", self.demo.session.session_token)
        problems = []
        for path in concrete_paths(self.demo):
            response = client.get(path)
            text = "" if response.streaming else response.content.decode("utf-8", "replace")
            problems += [f"GET {path} shows {secret!r}" for secret in private if secret in text]
        self.assert_none(problems)

    def test_nobody_changes_another_restaurants_records(self):
        """An empty change to someone else's record must be refused, not accepted."""
        rival = self.rival
        targets = {
            f"/owners/items/{rival.menu['Truffle Pasta'].pk}/": {"item_name": "Hacked"},
            f"/owners/categories/{rival.mains.pk}/": {"Category_name": "Hacked"},
            f"/owners/devices/{rival.tables[0].pk}/": {"table_name": "Hacked"},
            f"/owners/reservations/{rival.reservation.pk}/": {"customer_name": "Hacked"},
            f"/owners/orders/status/{rival.order.pk}/": {"status": "preparing"},
            f"/api/chef/orders/status/{rival.order.pk}/": {"status": "preparing"},
            f"/api/staff/orders/status/{rival.order.pk}/": {"status": "preparing"},
            f"/api/table-messages/{rival.table_message.pk}/": {"status": "resolved"},
            f"/api/leads/{rival.lead.pk}/": {"name": "Hacked"},
            f"/api/crm/customers/{rival.customer.pk}/": {"name": "Hacked"},
        }
        records = (rival.order, rival.reservation, rival.table_message, rival.lead, rival.customer)

        def saved():
            return [type(record).objects.filter(pk=record.pk).values().get() for record in records]

        before = saved()
        problems = []
        for visitor in self.visitors:
            if visitor == "admin":
                continue
            client = self.client_for(visitor)
            for path, change in targets.items():
                status = client.patch(path, change, format="json").status_code
                if status < 400:
                    problems.append(f"PATCH {path} as {visitor}: {status}")
        self.assert_none(problems)
        self.assertEqual(saved(), before)
