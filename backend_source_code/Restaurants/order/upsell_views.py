from __future__ import annotations

import logging
from collections import defaultdict
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay, TruncDate
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ChefStaff
from accounts.permissions import IsOwnerRole
from category.models import Category
from category.schema_guard import ensure_category_schema
from device.models import GuestSession
from item.models import Item
from restaurant.models import Restaurant
from .models import ItemAssociation, OrderItem, UpsellEvent, UpsellItemSetting, UpsellRule, UpsellSetting
from .schema_guard import ensure_upsell_tables
from .upsell import apply_suggestion_tone, build_item_context_upsell_suggestions
from .upsell_cache import get_restaurant_upsell_cache_versions
from .upsell_knowledge import (
    build_upsell_agent_context,
    call_upsell_llm,
    classify_item_roles,
    get_aggressiveness_policy,
    request_upsell_llm_decision,
    validated_upsell_agent_decision,
)
from .upsell_serializers import (
    UpsellItemSettingSerializer,
    UpsellEventCreateSerializer,
    UpsellRuleSerializer,
    UpsellSettingSerializer,
    build_item_stats_map,
)


logger = logging.getLogger(__name__)


UPSELL_SESSION_CAPS = {"subtle": 2, "moderate": 4, "aggressive": 6}
ORDER_ATTRIBUTED_REVENUE_Q = Q(
    action="accepted",
    metadata__reconciled_from_order=True,
)


def _ensure_upsell_schema() -> None:
    # Non-blocking runtime heal for partially migrated environments.
    ensure_upsell_tables()
    ensure_category_schema()


def get_restaurant_for_user(user, restaurant_id: Optional[int] = None) -> Optional[Restaurant]:
    role = getattr(user, "role", None)
    if role == "owner":
        if restaurant_id:
            restaurant = user.restaurants.filter(pk=restaurant_id).first()
            if restaurant:
                return restaurant
            return Restaurant.objects.filter(owner=user, pk=restaurant_id).first()
        restaurant = user.restaurants.first()
        if restaurant:
            return restaurant
        return Restaurant.objects.filter(owner=user).first()
    if role in {"manager", "chef", "staff"}:
        staff = ChefStaff.objects.filter(user=user).exclude(action="hold").select_related("restaurant").first()
        if staff:
            return staff.restaurant
    return None


def get_restaurant_for_guest_request(request) -> Optional[Restaurant]:
    session_token = (
        request.headers.get("X-Guest-Session-Token")
        or request.query_params.get("guest_session_token")
        or request.query_params.get("guest_token")
        or request.data.get("guest_session_token")
    )
    if not session_token:
        return None
    session = GuestSession.objects.filter(session_token=session_token).order_by("-is_active", "-created_at").first()
    if not session:
        return None
    return session.device.restaurant


def _restaurant_timezone(restaurant: Restaurant):
    try:
        return ZoneInfo(restaurant.timezone or "Asia/Dubai")
    except ZoneInfoNotFoundError:
        return timezone.get_current_timezone()


def _date_range_queryset(base_qs, request, restaurant: Restaurant):
    restaurant_tz = _restaurant_timezone(restaurant)
    date_from_raw = request.query_params.get("date_from")
    date_to_raw = request.query_params.get("date_to")
    if date_from_raw:
        try:
            date_from = timezone.datetime.fromisoformat(date_from_raw).date()
            local_start = timezone.datetime.combine(
                date_from,
                timezone.datetime.min.time(),
                tzinfo=restaurant_tz,
            )
            base_qs = base_qs.filter(created_at__gte=local_start)
        except ValueError:
            pass
    if date_to_raw:
        try:
            date_to = timezone.datetime.fromisoformat(date_to_raw).date()
            local_end = timezone.datetime.combine(
                date_to + timezone.timedelta(days=1),
                timezone.datetime.min.time(),
                tzinfo=restaurant_tz,
            )
            base_qs = base_qs.filter(created_at__lt=local_end)
        except ValueError:
            pass
    return base_qs


def _upsell_analytics_summary(events, restaurant: Restaurant) -> dict:
    totals = events.aggregate(
        total_shown=Count("id", filter=Q(action="shown")),
        total_accepted=Count("id", filter=Q(action="accepted")),
        total_ordered_accepted=Count("id", filter=ORDER_ATTRIBUTED_REVENUE_Q),
        total_rejected=Count("id", filter=Q(action__in=["declined", "dismissed"])),
        upsell_revenue=Sum("upsell_price", filter=ORDER_ATTRIBUTED_REVENUE_Q),
        last_event_at=Max("created_at"),
    )
    total_shown = int(totals.get("total_shown") or 0)
    total_accepted = int(totals.get("total_accepted") or 0)
    total_ordered_accepted = int(totals.get("total_ordered_accepted") or 0)
    total_rejected = int(totals.get("total_rejected") or 0)
    upsell_revenue = totals.get("upsell_revenue") or Decimal("0")
    acceptance_rate = (
        float(total_accepted) / float(total_shown) * 100.0
        if total_shown
        else 0.0
    )
    avg_upsell_value = (
        upsell_revenue / total_ordered_accepted
        if total_ordered_accepted
        else Decimal("0")
    )

    setting = UpsellSetting.objects.filter(restaurant=restaurant).first()
    available_item_count = Item.objects.filter(
        restaurant=restaurant,
        availability=True,
    ).count()
    disabled_available_item_count = UpsellItemSetting.objects.filter(
        restaurant=restaurant,
        enabled=False,
        item__availability=True,
    ).count()

    return {
        "total_shown": total_shown,
        "total_accepted": total_accepted,
        "total_rejected": total_rejected,
        "acceptance_rate": round(acceptance_rate, 2),
        "upsell_revenue": format(Decimal(str(upsell_revenue)).normalize(), "f"),
        "avg_upsell_value": str(avg_upsell_value),
        "last_event_at": (
            totals["last_event_at"].isoformat()
            if totals.get("last_event_at")
            else None
        ),
        "generated_at": timezone.now().isoformat(),
        "engine_context": {
            "enabled": setting.enabled if setting else True,
            "strategy": setting.strategy if setting else "balanced",
            "aggressiveness": setting.aggressiveness if setting else "moderate",
            "tone": setting.tone if setting else "friendly",
            "trigger_points": {
                "add_to_cart": setting.show_after_add_to_cart if setting else True,
                "cart": setting.show_in_cart if setting else True,
                "before_payment": setting.show_before_payment if setting else True,
            },
            "enabled_item_count": max(
                available_item_count - disabled_available_item_count,
                0,
            ),
            "inventory_priority_count": UpsellItemSetting.objects.filter(
                restaurant=restaurant,
                enabled=True,
                inventory_priority=True,
                item__availability=True,
            ).count(),
            "active_rule_count": UpsellRule.objects.filter(
                restaurant=restaurant,
                is_active=True,
            ).count(),
            "tracked_pairing_count": ItemAssociation.objects.filter(
                restaurant=restaurant,
            ).count(),
        },
    }


def _broadcast_upsell_event_updated(restaurant_id: int) -> None:
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        async_to_sync(channel_layer.group_send)(
            f"restaurant_{restaurant_id}",
            {
                "type": "upsell_event_updated",
                "restaurant_id": restaurant_id,
            },
        )
    except Exception:
        logger.exception(
            "Could not broadcast upsell analytics update for restaurant %s",
            restaurant_id,
        )


def _safe_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_int_list(raw_value) -> list[int]:
    if raw_value is None:
        return []
    if isinstance(raw_value, list):
        values = raw_value
    else:
        values = str(raw_value).split(",")
    parsed: list[int] = []
    for value in values:
        candidate = str(value).strip()
        if not candidate:
            continue
        safe_value = _safe_int(candidate)
        if safe_value is not None:
            parsed.append(safe_value)
    return parsed


def _parse_signal_counts(raw_value) -> dict[int, float]:
    parsed: dict[int, float] = {}
    if raw_value is None:
        return parsed
    for chunk in str(raw_value).split(","):
        item = chunk.strip()
        if not item:
            continue
        if ":" in item:
            raw_id, raw_count = item.split(":", 1)
        else:
            raw_id, raw_count = item, "1"
        key = _safe_int(raw_id)
        if key is None:
            continue
        try:
            parsed[key] = max(0.0, float(raw_count))
        except (TypeError, ValueError):
            parsed[key] = 1.0
    return parsed


def _parse_signal_id_set(raw_value) -> list[int]:
    return _parse_int_list(raw_value)


def _stage_bonus_for_item(
    stage: str,
    item: Item,
    *,
    category_name_hint: str = "",
    category_type_hint: str = "",
) -> int:
    stage_key = str(stage or "").strip().lower()
    category_type = str(category_type_hint or "").strip().lower()
    category_name = str(category_name_hint or "").lower()
    if not category_type or not category_name:
        category_name = category_name or str(getattr(getattr(item, "category", None), "Category_name", "") or "").lower()
        category_type = category_type or str(getattr(getattr(item, "category", None), "category_type", "") or "").strip().lower()
    if not category_type:
        if any(token in category_name for token in ("drink", "coffee", "tea", "juice", "beverage")):
            category_type = "drink"
        elif any(token in category_name for token in ("dessert", "cake", "sweet", "ice cream")):
            category_type = "dessert"
        elif any(token in category_name for token in ("starter", "appetizer", "snack", "side")):
            category_type = "starter"
        else:
            category_type = "main"

    if stage_key == "building":
        return 10 if category_type == "main" else 0
    if stage_key == "balanced":
        if category_type == "drink":
            return 10
        if category_type in {"starter", "dessert"}:
            return 5
        return 0
    if stage_key == "complete":
        if category_type == "dessert":
            return 10
        if category_type == "drink":
            return 5
        return 0
    return 0


def _compute_pairing_intelligence(restaurant: Restaurant, min_frequency: int = 2):
    completed_statuses = ["delivered", "completed", "served", "paid"]
    cutoff = timezone.now() - timezone.timedelta(days=60)
    order_item_rows = (
        OrderItem.objects.filter(
            order__restaurant=restaurant,
            order__created_time__gte=cutoff,
        )
        .filter(
            Q(order__status__in=completed_statuses)
            | Q(order__payment_status="paid")
        )
        .exclude(order__status__in=["cancelled", "canceled"])
        .values("order_id", "item_id", "id")
        .order_by("order_id", "id")
    )

    order_to_item_ids = defaultdict(list)
    for row in order_item_rows:
        item_id = int(row["item_id"])
        order_items = order_to_item_ids[int(row["order_id"])]
        if item_id not in order_items:
            order_items.append(item_id)

    directed_pair_counts = defaultdict(int)
    item_counts = defaultdict(int)
    for item_ids in order_to_item_ids.values():
        for source_id in item_ids:
            item_counts[source_id] += 1
        # Preserve observed add order. A->B is learned only when B was actually
        # added after A; do not manufacture the reverse B->A association.
        for source_index, source_id in enumerate(item_ids):
            for target_id in item_ids[source_index + 1:]:
                directed_pair_counts[(source_id, target_id)] += 1

    now_ts = timezone.now()
    computed_pairs = set()
    existing_rows = {
        (row.source_item_id, row.target_item_id): row
        for row in ItemAssociation.objects.filter(restaurant=restaurant)
    }
    rows_to_update = []
    rows_to_create = []

    total_orders = max(len(order_to_item_ids), 1)

    for (source_id, target_id), frequency in directed_pair_counts.items():
        if frequency < min_frequency:
            continue
        source_count = max(item_counts.get(source_id, 1), 1)
        target_count = max(item_counts.get(target_id, 1), 1)
        lift = (Decimal(frequency) * Decimal(total_orders)) / (Decimal(source_count) * Decimal(target_count))
        # Normalize lift into 0..1 while keeping lift <= 1 near zero.
        association_strength = max(Decimal("0"), min(Decimal("1"), (lift - Decimal("1")) / Decimal("4")))
        computed_pairs.add((source_id, target_id))

        existing = existing_rows.get((source_id, target_id))
        if existing:
            existing.co_order_frequency = int(frequency)
            existing.association_strength = association_strength
            existing.last_computed_at = now_ts
            rows_to_update.append(existing)
        else:
            rows_to_create.append(
                ItemAssociation(
                    restaurant=restaurant,
                    source_item_id=source_id,
                    target_item_id=target_id,
                    co_order_frequency=int(frequency),
                    association_strength=association_strength,
                    last_computed_at=now_ts,
                )
            )

    stale_rows = []
    for key, row in existing_rows.items():
        if key in computed_pairs:
            continue
        if row.co_order_frequency == 0 and Decimal(row.association_strength or 0) == 0:
            continue
        row.co_order_frequency = 0
        row.association_strength = Decimal("0")
        row.last_computed_at = now_ts
        stale_rows.append(row)

    if rows_to_create:
        ItemAssociation.objects.bulk_create(rows_to_create)
    if rows_to_update:
        ItemAssociation.objects.bulk_update(
            rows_to_update,
            ["co_order_frequency", "association_strength", "last_computed_at"],
        )
    if stale_rows:
        ItemAssociation.objects.bulk_update(
            stale_rows,
            ["co_order_frequency", "association_strength", "last_computed_at"],
        )

    assoc_rows = (
        ItemAssociation.objects.filter(restaurant=restaurant, co_order_frequency__gte=min_frequency)
        .select_related("source_item", "target_item")
        .order_by("-co_order_frequency", "-association_strength", "-times_accepted")[:50]
    )

    results = []
    for row in assoc_rows:
        shown_count = int(row.times_shown or 0)
        accepted_count = int(row.times_accepted or 0)
        results.append(
            {
                "source_item_id": row.source_item_id,
                "source_item_name": row.source_item.item_name,
                "target_item_id": row.target_item_id,
                "target_item_name": row.target_item.item_name,
                "frequency": int(row.co_order_frequency or 0),
                "association_strength": round(float(row.association_strength or 0), 6),
                "shown_count": shown_count,
                "accepted_count": accepted_count,
                "dismissed_count": int(row.times_dismissed or 0),
                "accept_rate": round((accepted_count / shown_count * 100.0) if shown_count else 0.0, 2),
            }
        )
    return results


def _get_pairing_intelligence_rows(restaurant: Restaurant, min_frequency: int = 2):
    assoc_rows = (
        ItemAssociation.objects.filter(restaurant=restaurant, co_order_frequency__gte=min_frequency)
        .select_related("source_item", "target_item")
        .order_by("-co_order_frequency", "-association_strength", "-times_accepted")[:50]
    )

    results = []
    for row in assoc_rows:
        shown_count = int(row.times_shown or 0)
        accepted_count = int(row.times_accepted or 0)
        results.append(
            {
                "source_item_id": row.source_item_id,
                "source_item_name": row.source_item.item_name,
                "target_item_id": row.target_item_id,
                "target_item_name": row.target_item.item_name,
                "frequency": int(row.co_order_frequency or 0),
                "association_strength": round(float(row.association_strength or 0), 6),
                "shown_count": shown_count,
                "accepted_count": accepted_count,
                "dismissed_count": int(row.times_dismissed or 0),
                "accept_rate": round((accepted_count / shown_count * 100.0) if shown_count else 0.0, 2),
            }
        )
    return results


class UpsellSettingsAPIView(APIView):
    permission_classes = [AllowAny]

    def get_permissions(self):
        permission_classes = [AllowAny] if self.request.method == "GET" else [IsOwnerRole]
        return [permission() for permission in permission_classes]

    @staticmethod
    def _response(setting: UpsellSetting) -> Response:
        menu_version, config_version = get_restaurant_upsell_cache_versions(
            setting.restaurant_id
        )
        payload = dict(UpsellSettingSerializer(setting).data)
        payload.update(
            {
                "menu_version": menu_version,
                "config_version": config_version,
                "session_cap": UPSELL_SESSION_CAPS.get(setting.aggressiveness, 4),
            }
        )
        response = Response(payload)
        response["Cache-Control"] = "no-store, max-age=0"
        response["Pragma"] = "no-cache"
        return response

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = None
        if request.user and request.user.is_authenticated:
            restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            restaurant = get_restaurant_for_guest_request(request)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        setting, _ = UpsellSetting.objects.get_or_create(restaurant=restaurant)
        return self._response(setting)

    def put(self, request):
        _ensure_upsell_schema()
        if not (request.user and request.user.is_authenticated):
            return Response({"detail": "Authentication required."}, status=status.HTTP_401_UNAUTHORIZED)
        if getattr(request.user, "role", None) not in {"owner", "manager"}:
            return Response(
                {"detail": "You do not have permission to manage AI Upsell settings."},
                status=status.HTTP_403_FORBIDDEN,
            )
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        setting, _ = UpsellSetting.objects.get_or_create(restaurant=restaurant)
        serializer = UpsellSettingSerializer(setting, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        setting = serializer.save()
        return self._response(setting)

    def patch(self, request):
        return self.put(request)


class UpsellRulesAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        # Clean historical invalid self-pairing rules so the Settings tab never
        # shows or applies "Burger -> Burger" style overrides.
        UpsellRule.objects.filter(
            restaurant=restaurant,
            source_item_id__isnull=False,
            source_item_id=F("target_item_id"),
        ).delete()
        rules = UpsellRule.objects.filter(restaurant=restaurant).select_related("source_item", "target_item").order_by("-id")
        serializer = UpsellRuleSerializer(rules, many=True)
        return Response(serializer.data)

    def post(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        serializer = UpsellRuleSerializer(data=request.data, context={"restaurant": restaurant})
        serializer.is_valid(raise_exception=True)
        serializer.save(restaurant=restaurant)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class UpsellApplyPairingsAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def post(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response(
                {"detail": "Restaurant not found for user."},
                status=status.HTTP_404_NOT_FOUND,
            )

        pairings = (
            ItemAssociation.objects.filter(
                restaurant=restaurant,
                co_order_frequency__gte=2,
            )
            .exclude(source_item_id=F("target_item_id"))
            .select_related("source_item", "target_item")
            .order_by("-association_strength", "-co_order_frequency", "id")
        )
        existing_rule_keys = set(
            UpsellRule.objects.filter(restaurant=restaurant).values_list(
                "source_item_id",
                "target_item_id",
            )
        )
        applied = 0
        skipped = 0

        with transaction.atomic():
            for pairing in pairings:
                rule_key = (pairing.source_item_id, pairing.target_item_id)
                if rule_key in existing_rule_keys:
                    skipped += 1
                    continue
                UpsellRule.objects.create(
                    restaurant=restaurant,
                    type="pair",
                    source_item=pairing.source_item,
                    target_item=pairing.target_item,
                    is_active=True,
                )
                existing_rule_keys.add(rule_key)
                applied += 1

        return Response(
            {"success": True, "applied": applied, "skipped": skipped},
            status=status.HTTP_200_OK,
        )


class UpsellRuleDeleteAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def delete(self, request, pk: int):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        deleted_count, _ = UpsellRule.objects.filter(restaurant=restaurant, pk=pk).delete()
        if not deleted_count:
            return Response({"detail": "Rule not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UpsellEventCreateAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        _ensure_upsell_schema()
        session_token = request.headers.get("X-Guest-Session-Token") or request.data.get("guest_session_token")
        session = None
        restaurant = None
        device = None

        if request.user and request.user.is_authenticated:
            restaurant = get_restaurant_for_user(request.user)
            if restaurant and request.data.get("table_number"):
                device = restaurant.devices.filter(table_name=request.data.get("table_number")).first()

        if session_token:
            session = GuestSession.objects.filter(session_token=session_token).order_by("-is_active", "-created_at").first()
            if session:
                restaurant = session.device.restaurant
                device = session.device

        if not restaurant:
            return Response({"detail": "Unable to resolve restaurant for upsell event."}, status=status.HTTP_400_BAD_REQUEST)

        serializer = UpsellEventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        upsell_item = payload.get("upsell_item")
        if upsell_item and upsell_item.restaurant_id != restaurant.id:
            return Response({"detail": "upsell_item does not belong to this restaurant."}, status=status.HTTP_400_BAD_REQUEST)

        event_time = timezone.now()
        local_event_time = event_time.astimezone(_restaurant_timezone(restaurant))
        table_number = payload.get("table_number") or getattr(device, "table_name", "") or getattr(device, "table_number", "")
        upsell_item_name = payload.get("upsell_item_name") or (upsell_item.item_name if upsell_item else "")
        upsell_category = payload.get("upsell_category") or (
            getattr(getattr(upsell_item, "category", None), "Category_name", "") if upsell_item else ""
        )

        # Prevent obvious double-counting of rapid duplicate actions from client retries.
        duplicate_window_start = event_time - timezone.timedelta(seconds=5)
        duplicate_exists = UpsellEvent.objects.filter(
            restaurant=restaurant,
            session_id=payload["session_id"],
            trigger_point=payload["trigger_point"],
            action=payload["action"],
            upsell_item=upsell_item,
            created_at__gte=duplicate_window_start,
        ).exists()
        if duplicate_exists:
            return Response({"status": "duplicate_ignored"}, status=status.HTTP_200_OK)

        # Checkout can reconcile an accepted upsell before the original
        # fire-and-forget client request arrives. Do not count that delayed
        # request a second time.
        if payload["action"] == "accepted" and session and upsell_item:
            reconciled_window_start = event_time - timezone.timedelta(hours=2)
            recent_acceptances = UpsellEvent.objects.filter(
                restaurant=restaurant,
                guest_session=session,
                action="accepted",
                upsell_item=upsell_item,
                created_at__gte=reconciled_window_start,
            ).order_by("-created_at")
            if any((event.metadata or {}).get("order_id") for event in recent_acceptances[:10]):
                return Response({"status": "duplicate_ignored"}, status=status.HTTP_200_OK)

        # An acceptance records customer intent, not earned revenue. Its price
        # becomes authoritative only after order creation reconciles the exact
        # suggested item against a persisted order line.
        event_price = (
            Decimal("0")
            if payload["action"] == "accepted"
            else payload.get("upsell_price", Decimal("0"))
        )
        UpsellEvent.objects.create(
            restaurant=restaurant,
            guest_session=session,
            device=device,
            session_id=payload["session_id"],
            table_number=table_number,
            trigger_point=payload["trigger_point"],
            action=payload["action"],
            upsell_item=upsell_item,
            upsell_item_name=upsell_item_name,
            upsell_category=upsell_category,
            upsell_price=event_price,
            cart_value_at_time=payload.get("cart_value_at_time", Decimal("0")),
            cart_item_count=payload.get("cart_item_count", 0),
            # The restaurant timezone is authoritative for analytics. Client
            # clocks/timezones are not reliable and previously shifted daily
            # and hourly performance metrics.
            hour_of_day=local_event_time.hour,
            day_of_week=local_event_time.weekday(),
            metadata=payload.get("metadata", {}),
            created_at=event_time,
        )
        _broadcast_upsell_event_updated(restaurant.id)
        return Response({"status": "ok"}, status=status.HTTP_201_CREATED)


def reconcile_order_upsell_acceptances(*, order, acceptances, session_id=""):
    """Attach accepted upsells to an order using authoritative order prices.

    Existing client events are claimed instead of duplicated. If the detached
    client event never arrived, the explicit AI-acceptance payload is reconciled
    against the saved order line so ordinary menu selections are never counted.
    """
    if not acceptances:
        return 0

    _ensure_upsell_schema()
    order_lines = {
        line.item_id: line
        for line in order.order_items.select_related("item__category").all()
    }
    if not order_lines:
        return 0

    event_time = timezone.now()
    local_event_time = event_time.astimezone(_restaurant_timezone(order.restaurant))
    table_number = (
        getattr(order.device, "table_name", "")
        or getattr(order.device, "table_number", "")
        or ""
    )
    normalized_session_id = (session_id or f"order-{order.id}")[:120]
    cart_item_count = sum(line.quantity for line in order_lines.values())
    reconciled = 0
    seen_item_ids = set()

    for acceptance in acceptances:
        try:
            item_id = int(acceptance.get("item"))
        except (AttributeError, TypeError, ValueError):
            continue
        trigger_point = str(acceptance.get("trigger_point") or "cart")
        if trigger_point not in {"add_to_cart", "cart", "before_payment"}:
            continue
        if item_id in seen_item_ids:
            continue
        seen_item_ids.add(item_id)

        order_line = order_lines.get(item_id)
        if order_line is None or order_line.item.restaurant_id != order.restaurant_id:
            continue

        candidates = list(
            UpsellEvent.objects.filter(
                restaurant=order.restaurant,
                guest_session=order.guest_session,
                session_id=normalized_session_id,
                action="accepted",
                upsell_item_id=item_id,
                created_at__gte=event_time - timezone.timedelta(hours=2),
            ).order_by("-created_at")[:20]
        )
        already_reconciled = next(
            (
                event
                for event in candidates
                if str((event.metadata or {}).get("order_id")) == str(order.id)
            ),
            None,
        )
        if already_reconciled:
            continue

        event = next(
            (
                candidate
                for candidate in candidates
                if not (candidate.metadata or {}).get("order_id")
                and candidate.trigger_point == trigger_point
            ),
            None,
        )
        metadata = dict((event.metadata if event else {}) or {})
        metadata.update(
            {
                "order_id": order.id,
                "reconciled_from_order": True,
                "attribution_source": "ai_suggestion_acceptance",
            }
        )
        attributed_revenue = order_line.price * order_line.quantity

        if event:
            event.upsell_price = attributed_revenue
            event.cart_value_at_time = order.total_price
            event.cart_item_count = cart_item_count
            event.metadata = metadata
            event.save(
                update_fields=[
                    "upsell_price",
                    "cart_value_at_time",
                    "cart_item_count",
                    "metadata",
                ]
            )
        else:
            item = order_line.item
            UpsellEvent.objects.create(
                restaurant=order.restaurant,
                guest_session=order.guest_session,
                device=order.device,
                session_id=normalized_session_id,
                table_number=table_number,
                trigger_point=trigger_point,
                action="accepted",
                upsell_item=item,
                upsell_item_name=item.item_name,
                upsell_category=getattr(item.category, "Category_name", "") or "",
                upsell_price=attributed_revenue,
                cart_value_at_time=order.total_price,
                cart_item_count=cart_item_count,
                hour_of_day=local_event_time.hour,
                day_of_week=local_event_time.weekday(),
                metadata=metadata,
                created_at=event_time,
            )
        reconciled += 1

    if reconciled:
        _broadcast_upsell_event_updated(order.restaurant_id)
    return reconciled


class UpsellAssociationStatsAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        _ensure_upsell_schema()
        session_token = request.headers.get("X-Guest-Session-Token") or request.data.get("guest_session_token")
        restaurant = None

        if request.user and request.user.is_authenticated:
            restaurant = get_restaurant_for_user(request.user)

        if session_token:
            session = GuestSession.objects.filter(session_token=session_token).order_by("-is_active", "-created_at").first()
            if session:
                restaurant = session.device.restaurant

        # Keep endpoint non-blocking for client flows; return 200 if restaurant cannot be resolved.
        if not restaurant:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        action = str(request.data.get("action") or "").strip().lower()
        trigger_point = str(request.data.get("trigger_point") or "").strip().lower()
        source_item_raw = request.data.get("source_item_id")
        source_items_raw = request.data.get("source_item_ids")
        target_item_raw = request.data.get("upsell_item_id")

        if action not in {"shown", "accepted", "dismissed"}:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)
        if trigger_point not in {"add_to_cart", "cart", "before_payment"}:
            trigger_point = "add_to_cart"
        source_item_ids = _parse_int_list(source_items_raw)
        if str(source_item_raw).isdigit():
            source_item_ids.append(int(source_item_raw))
        source_item_ids = sorted({item_id for item_id in source_item_ids if item_id > 0})
        if not source_item_ids or not str(target_item_raw).isdigit():
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        target_item_id = int(target_item_raw)
        target_item = Item.objects.filter(id=target_item_id, restaurant=restaurant).first()
        if not target_item:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        source_items = list(
            Item.objects.filter(
                id__in=[item_id for item_id in source_item_ids if item_id != target_item_id],
                restaurant=restaurant,
            )
        )
        if not source_items:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        updated_count = 0
        for source_item in source_items:
            association, _ = ItemAssociation.objects.get_or_create(
                restaurant=restaurant,
                source_item=source_item,
                target_item=target_item,
            )
            if action == "shown":
                association.times_shown = int(association.times_shown or 0) + 1
            elif action == "accepted":
                association.times_accepted = int(association.times_accepted or 0) + 1
                # Cart acceptance is intent only. Revenue is authoritative only
                # after the accepted item is present in a successfully created
                # order, which is tracked by UpsellEvent reconciliation.
            else:
                association.times_dismissed = int(association.times_dismissed or 0) + 1
            association.save(update_fields=["times_shown", "times_accepted", "times_dismissed", "revenue_generated", "updated_at"])
            updated_count += 1
        return Response({"status": "ok", "updated": updated_count}, status=status.HTTP_200_OK)


class UpsellSmartSuggestionsAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = None
        if request.user and request.user.is_authenticated:
            restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            restaurant = get_restaurant_for_guest_request(request)
        if not restaurant:
            restaurant_id = _safe_int(request.query_params.get("restaurantId") or request.query_params.get("restaurant_id"))
            if restaurant_id:
                restaurant = Restaurant.objects.filter(id=restaurant_id).first()
        if not restaurant:
            return Response({"detail": "Restaurant not resolved."}, status=status.HTTP_404_NOT_FOUND)

        cart_item_ids = set(
            _parse_int_list(request.query_params.get("cartItemIds") or request.query_params.get("cart_item_ids"))
        )
        if not cart_item_ids:
            return Response({"results": [], "suggestions": [], "count": 0})

        exclude_item_ids = set(
            _parse_int_list(request.query_params.get("excludeItemIds") or request.query_params.get("exclude_item_ids"))
        )
        source_item_id = _safe_int(request.query_params.get("sourceItemId") or request.query_params.get("source_item_id"))
        trigger_point = str(
            request.query_params.get("triggerPoint") or request.query_params.get("trigger_point") or "cart"
        ).strip().lower()
        if trigger_point not in {"add_to_cart", "cart", "before_payment"}:
            trigger_point = "cart"
        try:
            limit = max(1, min(int(request.query_params.get("limit") or 5), 20))
        except (TypeError, ValueError):
            limit = 5
        session_id = str(request.query_params.get("session_id") or request.query_params.get("sessionId") or "").strip()[:120]

        setting, _ = UpsellSetting.objects.get_or_create(restaurant=restaurant)
        menu_version, config_version = get_restaurant_upsell_cache_versions(restaurant.id)
        session_cap = UPSELL_SESSION_CAPS.get(setting.aggressiveness, 4)
        aggressiveness_policy = get_aggressiveness_policy(setting.aggressiveness)
        session_events = UpsellEvent.objects.none()
        suggestions_shown = 0
        surface_suggestions_shown = 0
        declined_item_ids = set()
        if session_id:
            session_events = UpsellEvent.objects.filter(restaurant=restaurant, session_id=session_id)
            menu_suggestions_shown = session_events.filter(
                action="shown",
                trigger_point="add_to_cart",
            ).count()
            cart_suggestions_shown = session_events.filter(
                action="shown",
                trigger_point__in=("cart", "before_payment"),
            ).count()
            # The session limit is an absolute total across all trigger points.
            # Never clamp an already-over-limit surface before checking it, or
            # extra events can be hidden and a new surface incorrectly allowed.
            suggestions_shown = menu_suggestions_shown + cart_suggestions_shown
            surface_trigger_points = (
                ("add_to_cart",)
                if trigger_point == "add_to_cart"
                else ("cart", "before_payment")
            )
            surface_suggestions_shown = session_events.filter(
                action="shown",
                trigger_point__in=surface_trigger_points,
            ).count()
            declined_item_ids = set(
                session_events.filter(action__in=["declined", "dismissed"])
                .exclude(upsell_item_id__isnull=True)
                .values_list("upsell_item_id", flat=True)
            )
        trigger_setting_field = {
            "add_to_cart": "show_after_add_to_cart",
            "cart": "show_in_cart",
            "before_payment": "show_before_payment",
        }[trigger_point]
        if not setting.enabled or not getattr(setting, trigger_setting_field, True):
            return Response(
                {
                    "results": [],
                    "suggestions": [],
                    "count": 0,
                    "agent_decision": {
                        "suggest_nothing": True,
                        "reason": "Upsell trigger disabled by restaurant settings.",
                        "decision_source": "backend_settings",
                    },
                    "knowledge_base": {
                        "menu_version": menu_version,
                        "config_version": config_version,
                        "decision_source": "backend_settings",
                    },
                }
            )

        if session_id and suggestions_shown >= session_cap:
            return Response(
                {
                    "results": [],
                    "suggestions": [],
                    "count": 0,
                    "agent_decision": {
                        "suggest_nothing": True,
                        "reason": "Session cap reached.",
                        "decision_source": "backend_session_cap",
                    },
                    "knowledge_base": {
                        "menu_version": menu_version,
                        "config_version": config_version,
                        "decision_source": "backend_session_cap",
                    },
                }
            )

        surface_cap = (
            aggressiveness_policy["menu_max_calls"]
            if trigger_point == "add_to_cart"
            else aggressiveness_policy["cart_max_calls"]
        )
        if session_id and surface_suggestions_shown >= surface_cap:
            return Response(
                {
                    "results": [],
                    "suggestions": [],
                    "count": 0,
                    "agent_decision": {
                        "suggest_nothing": True,
                        "reason": "Upsell allowance for this surface has been reached.",
                        "decision_source": "backend_surface_cap",
                    },
                    "knowledge_base": {
                        "menu_version": menu_version,
                        "config_version": config_version,
                        "decision_source": "backend_surface_cap",
                    },
                }
            )

        declined_roles = set()
        if declined_item_ids:
            declined_items = Item.objects.select_related("category", "sub_category").filter(
                restaurant=restaurant,
                id__in=declined_item_ids,
            )
            for declined_item in declined_items:
                declined_roles.update(classify_item_roles(declined_item))

        effective_excluded_item_ids = exclude_item_ids.union(declined_item_ids)
        signal_payload = {
            "category_declines": _parse_signal_counts(request.query_params.get("category_declines")),
            "category_views": _parse_signal_counts(request.query_params.get("category_views")),
            "recently_removed_category_ids": _parse_signal_id_set(request.query_params.get("removed_categories")),
            "suggestions_shown": suggestions_shown,
            "declined_roles": sorted(declined_roles),
            "declined_item_ids": sorted(declined_item_ids),
            "excluded_item_ids": sorted(effective_excluded_item_ids),
        }

        engine_rows = build_item_context_upsell_suggestions(
            restaurant,
            cart_item_ids,
            limit=5,
            trigger_point=trigger_point,
            source_item_id=source_item_id,
            session_signals=signal_payload,
            apply_surface_limit=False,
        )

        excluded_ids = cart_item_ids.union(effective_excluded_item_ids)
        eligible_engine_rows = [
            row
            for row in engine_rows
            if row.get("item") and row["item"].id not in excluded_ids
        ]
        # Balanced recommendations must preserve the backend's strongest
        # culinary pairing. The LLM still writes the customer-facing copy, but
        # it cannot replace a primary match (for example, burger + cola) with a
        # weaker candidate from the broader valid shortlist.
        strategy = str(getattr(setting, "strategy", "balanced") or "balanced").strip().lower()
        if strategy in {"balanced", "highest_conversion"}:
            primary_pair_rows = [
                row for row in eligible_engine_rows if row.get("primary_culinary_pair")
            ]
            if primary_pair_rows:
                eligible_engine_rows = primary_pair_rows
        elif strategy in {"max_revenue", "highest_margin", "premium_experience", "margin"}:
            # Maximise Revenue is a backend business rule, not an LLM hint.
            # Role/gap, availability, exclusions, and manual rules have already
            # produced a valid complementary cohort; expose only its highest-
            # priced item(s) so the LLM cannot replace them with a cheaper one.
            if eligible_engine_rows:
                highest_price = max(
                    Decimal(str(row["item"].price or 0))
                    for row in eligible_engine_rows
                )
                eligible_engine_rows = [
                    row
                    for row in eligible_engine_rows
                    if Decimal(str(row["item"].price or 0)) == highest_price
                ]
        elif strategy in {"move_stock", "inventory_movement", "volume"}:
            # Move Stock is a backend business rule, not an LLM preference.
            # Keep explicit inventory targets authoritative when configured,
            # then expose only the lowest-selling eligible cohort to the LLM.
            # This prevents a stronger culinary or popularity signal from
            # selecting a higher-selling item from the wider shortlist.
            inventory_rows = [
                row for row in eligible_engine_rows if row.get("inventory_priority")
            ]
            move_stock_rows = inventory_rows or eligible_engine_rows
            if move_stock_rows:
                lowest_order_count = min(
                    int(row.get("order_count_30d") or 0)
                    for row in move_stock_rows
                )
                eligible_engine_rows = [
                    row
                    for row in move_stock_rows
                    if int(row.get("order_count_30d") or 0) == lowest_order_count
                ]
        cart_items = list(
            Item.objects.select_related("category", "sub_category").filter(
                restaurant=restaurant,
                id__in=cart_item_ids,
            )
        )
        agent_context = build_upsell_agent_context(
            restaurant=restaurant,
            setting=setting,
            cart_items=cart_items,
            candidate_rows=eligible_engine_rows,
            trigger_point=trigger_point,
            hour=timezone.localtime(timezone.now()).hour,
            source_item_id=source_item_id,
            session_signals=signal_payload,
        )
        # Identical validated contexts can reuse a recent LLM decision across
        # sessions. Cart, candidate, pricing, score, and availability changes
        # are all represented in the cache key.
        cache_scope = f"restaurant:{restaurant.id}"
        async_llm = str(
            request.query_params.get("async_llm")
            or request.query_params.get("asyncLlm")
            or ""
        ).strip().lower() in {"1", "true", "yes"}
        if async_llm:
            llm_decision, llm_status = request_upsell_llm_decision(
                agent_context,
                cache_scope=cache_scope,
                background=True,
            )
        else:
            llm_decision, llm_status = call_upsell_llm(
                agent_context,
                cache_scope=cache_scope,
            )

        if llm_status == "pending":
            return Response(
                {
                    "status": "pending",
                    "pending": True,
                    "retry_after_ms": 400,
                    "results": [],
                    "suggestions": [],
                    "count": 0,
                    "agent_decision": {
                        "suggest_nothing": False,
                        "decision_source": "llm_pending",
                        "llm_status": "pending",
                    },
                    "knowledge_base": {
                        "menu_version": menu_version,
                        "config_version": config_version,
                        "venue_type": agent_context.get("restaurant", {}).get("venue_type", "restaurant"),
                        "cart_roles": agent_context.get("cart_roles", []),
                        "target_roles": agent_context.get("target_roles", []),
                        "candidate_count": len(agent_context.get("candidates", [])),
                        "llm_ready": bool(agent_context.get("candidates")),
                        "llm_status": "pending",
                        "decision_source": "llm_pending",
                    },
                },
                status=status.HTTP_202_ACCEPTED,
            )
        agent_decision = validated_upsell_agent_decision(
            llm_decision,
            eligible_engine_rows,
            llm_status=llm_status,
        )
        logger.info(
            "CleverDining upsell agent decision",
            extra={
                "restaurant_id": restaurant.id,
                "session_id": session_id,
                "trigger_point": trigger_point,
                "candidate_ids": [candidate.get("id") for candidate in agent_context.get("candidates", [])],
                "decision_source": agent_decision.get("decision_source"),
                "suggested_item_id": agent_decision.get("suggested_item_id"),
                "suggest_nothing": agent_decision.get("suggest_nothing"),
                "llm_status": llm_status,
                "llm_provider": agent_decision.get("llm_provider", ""),
                "llm_model": agent_decision.get("llm_model", ""),
                "reasoning": agent_decision.get("reasoning", ""),
            },
        )

        if agent_decision.get("suggest_nothing"):
            display_rows = []
        else:
            selected_item_id = _safe_int(agent_decision.get("suggested_item_id"))
            display_rows = [
                row for row in eligible_engine_rows if row.get("item") and row["item"].id == selected_item_id
            ]

        if trigger_point in {"add_to_cart", "before_payment"} or setting.aggressiveness == "subtle":
            display_limit = 1
        else:
            display_limit = 2
        display_rows = display_rows[: min(limit, display_limit)]

        results = []
        for row in display_rows:
            item = row.get("item")
            if not item:
                continue
            is_agent_selection = (
                not agent_decision.get("suggest_nothing")
                and _safe_int(agent_decision.get("suggested_item_id")) == item.id
            )
            suggestion_copy = (
                str(agent_decision.get("suggestion_copy") or "")
                if is_agent_selection
                else str(row.get("message") or "")
            )
            suggestion_copy = apply_suggestion_tone(setting, item, suggestion_copy)
            image_url = ""
            try:
                if getattr(item, "image1", None):
                    image_url = request.build_absolute_uri(item.image1.url)
            except Exception:
                image_url = ""
            results.append(
                {
                    "id": item.id,
                    "item_id": item.id,
                    "item_name": item.item_name,
                    "price": str(item.price or Decimal("0")),
                    "description": item.description or "",
                    "slug": item.slug or "",
                    "category": item.category_id,
                    "category_id": item.category_id,
                    "sub_category": item.sub_category_id,
                    "sub_category_id": item.sub_category_id,
                    "category_name": getattr(item.category, "Category_name", "") if item.category_id else "",
                    "image1": image_url,
                    "image_url": image_url,
                    "availability": bool(item.availability),
                    "upsell_rule": row.get("rule", ""),
                    "upsell_message": suggestion_copy,
                    "suggestion_copy": suggestion_copy,
                    "upsell_score": row.get("score", 0),
                    "upsell_stage": row.get("stage", ""),
                    "target_role": row.get("target_role", ""),
                    "candidate_roles": row.get("candidate_roles", []),
                    "cart_roles": row.get("cart_roles", []),
                    "venue_type": row.get("venue_type", agent_context.get("restaurant", {}).get("venue_type", "restaurant")),
                    "agent_reasoning": agent_decision.get("reasoning", "") if is_agent_selection else row.get("agent_reasoning", ""),
                    "decision_source": "llm",
                    "association_strength": row.get("historical_max_strength", 0.0),
                    "co_order_frequency": row.get("historical_max_frequency", 0),
                }
            )

        response_payload = {
            "results": results[:limit],
            "suggestions": results[:limit],
            "count": len(results),
            "agent_decision": agent_decision,
            "knowledge_base": {
                "menu_version": menu_version,
                "config_version": config_version,
                "venue_type": agent_context.get("restaurant", {}).get("venue_type", "restaurant"),
                "cart_roles": agent_context.get("cart_roles", []),
                "target_roles": agent_context.get("target_roles", []),
                "candidate_count": len(agent_context.get("candidates", [])),
                "llm_ready": bool(agent_context.get("candidates")),
                "llm_status": llm_status,
                "decision_source": agent_decision.get("decision_source", "llm_unavailable"),
            },
        }
        if str(request.query_params.get("debug_agent_context") or "").lower() in {"1", "true", "yes"}:
            response_payload["agent_context"] = agent_context
        return Response(response_payload)


class UpsellAnalyticsAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def get(self, request):
        _ensure_upsell_schema()
        requested_restaurant_id = _safe_int(
            request.query_params.get("restaurantId")
            or request.query_params.get("restaurant_id")
        )
        restaurant = get_restaurant_for_user(
            request.user,
            restaurant_id=requested_restaurant_id,
        )
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        events = _date_range_queryset(
            UpsellEvent.objects.filter(restaurant=restaurant),
            request,
            restaurant,
        )
        restaurant_tz = _restaurant_timezone(restaurant)
        summary = _upsell_analytics_summary(events, restaurant)
        if str(request.query_params.get("summary") or "").lower() in {
            "1",
            "true",
            "yes",
        }:
            return Response(summary)

        by_trigger_rows = (
            events.values("trigger_point")
            .annotate(
                shown=Count("id", filter=Q(action="shown")),
                accepted=Count("id", filter=Q(action="accepted")),
                rejected=Count("id", filter=Q(action__in=["declined", "dismissed"])),
                revenue=Sum("upsell_price", filter=ORDER_ATTRIBUTED_REVENUE_Q),
            )
            .order_by("trigger_point")
        )
        by_trigger_map = {row["trigger_point"]: row for row in by_trigger_rows}
        by_trigger = []
        for trigger in ["add_to_cart", "cart", "before_payment"]:
            row = by_trigger_map.get(trigger, {"shown": 0, "accepted": 0, "rejected": 0, "revenue": Decimal("0")})
            shown = int(row.get("shown") or 0)
            accepted = int(row.get("accepted") or 0)
            by_trigger.append(
                {
                    "trigger_point": trigger,
                    "shown": shown,
                    "accepted": accepted,
                    "rejected": int(row.get("rejected") or 0),
                    "acceptance_rate": (accepted / shown * 100.0) if shown else 0.0,
                    "revenue": str(row.get("revenue") or Decimal("0")),
                }
            )

        by_category_rows = (
            events.values("upsell_category")
            .annotate(
                shown=Count("id", filter=Q(action="shown")),
                accepted=Count("id", filter=Q(action="accepted")),
                rejected=Count("id", filter=Q(action__in=["declined", "dismissed"])),
                revenue=Sum("upsell_price", filter=ORDER_ATTRIBUTED_REVENUE_Q),
            )
            .order_by("-accepted", "-shown")
        )
        by_category = sorted(
            [
                {
                    "category": row["upsell_category"] or "Uncategorized",
                    "shown": row["shown"],
                    "accepted": row["accepted"],
                    "rejected": row["rejected"],
                    "acceptance_rate": (row["accepted"] / row["shown"] * 100.0) if row["shown"] else 0.0,
                    "revenue": str(row["revenue"] or Decimal("0")),
                }
                for row in by_category_rows
            ],
            key=lambda row: Decimal(row["revenue"]),
            reverse=True,
        )

        top_items_rows = (
            events.values("upsell_item_id", "upsell_item_name")
            .annotate(
                shown=Count("id", filter=Q(action="shown")),
                accepted=Count("id", filter=Q(action="accepted")),
                rejected=Count("id", filter=Q(action__in=["declined", "dismissed"])),
                revenue=Sum("upsell_price", filter=ORDER_ATTRIBUTED_REVENUE_Q),
            )
            .order_by("-accepted", "-revenue")[:25]
        )
        top_items_rows = list(top_items_rows)
        top_item_ids = {
            int(row["upsell_item_id"])
            for row in top_items_rows
            if row.get("upsell_item_id") is not None
        }
        top_item_image_urls: dict[int, str] = {}
        top_item_names: dict[int, str] = {}
        for item in Item.objects.filter(restaurant=restaurant, id__in=top_item_ids).only("id", "item_name", "image1"):
            top_item_names[item.id] = item.item_name or ""
            try:
                if item.image1:
                    top_item_image_urls[item.id] = request.build_absolute_uri(item.image1.url)
            except (ValueError, OSError):
                # Historical analytics should still render when an uploaded file
                # has been removed from storage.
                top_item_image_urls[item.id] = ""

        merged_top_items: dict[str, dict] = {}
        for row in top_items_rows:
            item_id = row.get("upsell_item_id")
            item_name = (top_item_names.get(item_id) if item_id else None) or row.get("upsell_item_name") or "Unknown"
            key = f"id:{item_id}" if item_id is not None else f"name:{str(item_name).strip().lower()}"
            bucket = merged_top_items.setdefault(
                key,
                {
                    "item_id": item_id,
                    "item_name": item_name,
                    "image_url": top_item_image_urls.get(item_id, "") if item_id is not None else "",
                    "shown": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "revenue": Decimal("0"),
                },
            )
            bucket["shown"] += int(row.get("shown") or 0)
            bucket["accepted"] += int(row.get("accepted") or 0)
            bucket["rejected"] += int(row.get("rejected") or 0)
            bucket["revenue"] += row.get("revenue") or Decimal("0")

        top_items = []
        for row in sorted(
            merged_top_items.values(),
            key=lambda item: (int(item["accepted"]), Decimal(item["revenue"]), int(item["shown"])),
            reverse=True,
        )[:25]:
            shown = int(row["shown"] or 0)
            accepted = int(row["accepted"] or 0)
            top_items.append(
                {
                    "item_id": row["item_id"],
                    "item_name": row["item_name"],
                    "image_url": row["image_url"],
                    "shown": shown,
                    "accepted": accepted,
                    "rejected": int(row["rejected"] or 0),
                    "acceptance_rate": (accepted / shown * 100.0) if shown else 0.0,
                    "revenue": str(row["revenue"] or Decimal("0")),
                }
            )

        by_hour_rows = (
            events.annotate(local_hour=ExtractHour("created_at", tzinfo=restaurant_tz))
            .values("local_hour")
            .annotate(
                shown=Count("id", filter=Q(action="shown")),
                accepted=Count("id", filter=Q(action="accepted")),
            )
            .order_by("local_hour")
        )
        hour_map = {int(row["local_hour"]): row for row in by_hour_rows}
        by_hour = []
        for hour in range(24):
            row = hour_map.get(hour, {"shown": 0, "accepted": 0})
            shown = int(row.get("shown") or 0)
            accepted = int(row.get("accepted") or 0)
            by_hour.append(
                {
                    "hour": hour,
                    "shown": shown,
                    "accepted": accepted,
                    "acceptance_rate": (accepted / shown * 100.0) if shown else 0.0,
                }
            )

        by_day_rows = (
            events.annotate(local_day=ExtractIsoWeekDay("created_at", tzinfo=restaurant_tz))
            .values("local_day")
            .annotate(
                shown=Count("id", filter=Q(action="shown")),
                accepted=Count("id", filter=Q(action="accepted")),
            )
            .order_by("local_day")
        )
        day_map = {int(row["local_day"]) - 1: row for row in by_day_rows}
        by_day = []
        for day in range(7):
            row = day_map.get(day, {"shown": 0, "accepted": 0})
            shown = int(row.get("shown") or 0)
            accepted = int(row.get("accepted") or 0)
            by_day.append(
                {
                    "day": day,
                    "shown": shown,
                    "accepted": accepted,
                    "acceptance_rate": (accepted / shown * 100.0) if shown else 0.0,
                }
            )

        revenue_trend_rows = (
            events.filter(
                action="accepted",
                metadata__reconciled_from_order=True,
            )
            .annotate(day=TruncDate("created_at", tzinfo=restaurant_tz))
            .values("day")
            .annotate(revenue=Sum("upsell_price"))
            .order_by("day")
        )
        revenue_trend = [
            {"date": row["day"].isoformat(), "revenue": str(row["revenue"] or Decimal("0"))}
            for row in revenue_trend_rows
        ]

        return Response(
            {
                **summary,
                "by_trigger": by_trigger,
                "by_category": by_category,
                "top_items": top_items,
                "by_hour": by_hour,
                "by_day": by_day,
                "revenue_trend": revenue_trend,
                "analytics_timezone": str(restaurant_tz),
                "local_today": timezone.now().astimezone(restaurant_tz).date().isoformat(),
            }
        )


class UpsellEventsByTableAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        table_number = (request.query_params.get("table_number") or "").strip()
        events = UpsellEvent.objects.filter(restaurant=restaurant)
        events = _date_range_queryset(events, request, restaurant)
        if table_number:
            events = events.filter(Q(table_number__iexact=table_number) | Q(device__table_name__iexact=table_number))

        rows = (
            events.order_by("-created_at")
            .values(
                "id",
                "session_id",
                "table_number",
                "trigger_point",
                "action",
                "upsell_item_id",
                "upsell_item_name",
                "upsell_category",
                "upsell_price",
                "cart_value_at_time",
                "cart_item_count",
                "hour_of_day",
                "day_of_week",
                "metadata",
                created_at_iso=F("created_at"),
            )[:500]
        )

        response_data = []
        for row in rows:
            response_data.append(
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "table_number": row["table_number"],
                    "trigger_point": row["trigger_point"],
                    "action": row["action"],
                    "upsell_item_id": row["upsell_item_id"],
                    "upsell_item_name": row["upsell_item_name"],
                    "upsell_category": row["upsell_category"],
                    "upsell_price": str(row["upsell_price"] or Decimal("0")),
                    "cart_value_at_time": str(row["cart_value_at_time"] or Decimal("0")),
                    "cart_item_count": row["cart_item_count"],
                    "hour_of_day": row["hour_of_day"],
                    "day_of_week": row["day_of_week"],
                    "metadata": row["metadata"] or {},
                    "created_at": row["created_at_iso"].isoformat() if row["created_at_iso"] else None,
                }
            )
        return Response({"events": response_data})


class UpsellItemsAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        search = (request.query_params.get("search") or "").strip().lower()
        category_id = request.query_params.get("category_id")

        items_qs = Item.objects.filter(restaurant=restaurant).order_by("item_name")
        if search:
            items_qs = items_qs.filter(item_name__icontains=search)
        if category_id and str(category_id).isdigit():
            items_qs = items_qs.filter(category_id=int(category_id))

        category_ids = list(items_qs.values_list("category_id", flat=True))
        category_name_map: dict[int, str] = {}
        if category_ids:
            try:
                category_name_map = {
                    int(category_pk): str(category_name or "")
                    for category_pk, category_name in Category.objects.filter(id__in=category_ids).values_list(
                        "id",
                        "Category_name",
                    )
                }
            except Exception:
                category_name_map = {}

        settings_map = {
            cfg.item_id: cfg
            for cfg in UpsellItemSetting.objects.filter(restaurant=restaurant, item_id__in=items_qs.values_list("id", flat=True))
        }
        stats_map = build_item_stats_map(restaurant.id)

        response_rows = []
        for item in items_qs:
            cfg = settings_map.get(item.id)
            stats = stats_map.get(item.id, {})
            image_url = ""
            try:
                if getattr(item, "image1", None):
                    image_url = request.build_absolute_uri(item.image1.url)
            except Exception:
                image_url = ""
            response_rows.append(
                {
                    "id": item.id,
                    "item": item.id,
                    "item_name": item.item_name,
                    "price": str(item.price),
                    "image_url": image_url,
                    "availability": bool(getattr(item, "availability", True)),
                    "category_id": item.category_id,
                    "category_name": category_name_map.get(item.category_id or 0, ""),
                    "enabled": cfg.enabled if cfg else True,
                    "inventory_priority": cfg.inventory_priority if cfg else False,
                    "shown_count": int(stats.get("shown_count", 0)),
                    "accepted_count": int(stats.get("accepted_count", 0)),
                    "rejected_count": int(stats.get("rejected_count", 0)),
                    "acceptance_rate": float(stats.get("acceptance_rate", 0.0)),
                }
            )

        return Response({"results": response_rows, "count": len(response_rows)})

    def patch(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        item_id = request.data.get("item_id") or request.data.get("item")
        if not item_id or not str(item_id).isdigit():
            return Response({"detail": "item_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            item = Item.objects.get(pk=int(item_id), restaurant=restaurant)
        except Item.DoesNotExist:
            return Response({"detail": "Item not found for this restaurant."}, status=status.HTTP_404_NOT_FOUND)

        cfg, _ = UpsellItemSetting.objects.get_or_create(restaurant=restaurant, item=item)
        if "enabled" in request.data:
            cfg.enabled = bool(request.data.get("enabled"))
        if "inventory_priority" in request.data:
            cfg.inventory_priority = bool(request.data.get("inventory_priority"))
        cfg.save()
        return Response(
            {
                "item": item.id,
                "enabled": cfg.enabled,
                "inventory_priority": cfg.inventory_priority,
            }
        )


class UpsellPairingIntelligenceAPIView(APIView):
    permission_classes = [IsOwnerRole]

    def get(self, request):
        _ensure_upsell_schema()
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)

        min_frequency_raw = request.query_params.get("min_frequency")
        try:
            min_frequency = max(2, int(min_frequency_raw or 2))
        except (TypeError, ValueError):
            min_frequency = 2
        results = _get_pairing_intelligence_rows(restaurant, min_frequency=min_frequency)
        return Response({"results": results[:50], "count": len(results), "computed_at": timezone.now().isoformat()})

    def post(self, request):
        _ensure_upsell_schema()
        # "Run Intelligence" trigger – computes fresh pairing insights from live data.
        restaurant = get_restaurant_for_user(request.user)
        if not restaurant:
            return Response({"detail": "Restaurant not found for user."}, status=status.HTTP_404_NOT_FOUND)
        min_frequency_raw = request.data.get("min_frequency") or request.query_params.get("min_frequency")
        try:
            min_frequency = max(2, int(min_frequency_raw or 2))
        except (TypeError, ValueError):
            min_frequency = 2
        results = _compute_pairing_intelligence(restaurant, min_frequency=min_frequency)
        return Response(
            {
                "status": "ok",
                "results": results[:50],
                "count": len(results),
                "computed_at": timezone.now().isoformat(),
            }
        )
