from datetime import timedelta
from decimal import Decimal
import json

from django.db import transaction
from django.db.models import Case, F, When, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncHour
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.exceptions import MethodNotAllowed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.access import IsFloorTeam, IsRestaurantManager, restaurant_ids_for_request
from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from device.models import Device
from message.models import TableMessage
from order.models import Order
from order.service_sales import service_sales, service_sales_by_period
from restaurant.models import Restaurant

from .models import Lead
from .qr_access import guest_session_for


PAID_ORDER_FILTER = Q(amount_paid__gt=0) | Q(payment_status="paid")
RECORDED_AMOUNT = Case(When(amount_paid__gt=0, then=F('amount_paid')), default=F('total_price'))


def _to_decimal(value):
    return Decimal(str(value or "0.00"))


def _order_queryset(request):
    return Order.objects.filter(restaurant_id__in=restaurant_ids_for_request(request))


def _safe_datetime(value, fallback):
    parsed = parse_datetime(str(value)) if value else None
    if parsed is None:
        return fallback
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _lead_payload(lead):
    return {
        "id": str(lead.id),
        "name": lead.name,
        "phone": lead.phone,
        "source": lead.source,
        "status": lead.status,
        "notes": lead.notes,
        "tags": lead.tags if isinstance(lead.tags, list) else [],
        "restaurantId": str(lead.restaurant_id) if lead.restaurant_id else None,
        "totalReservationAttempts": lead.total_reservation_attempts,
        "totalConfirmedReservations": lead.total_confirmed_reservations,
        "firstSeen": lead.first_seen.isoformat() if lead.first_seen else None,
        "lastSeen": lead.last_seen.isoformat() if lead.last_seen else None,
        "createdAt": lead.created_at.isoformat() if lead.created_at else None,
        "updatedAt": lead.updated_at.isoformat() if lead.updated_at else None,
    }


def _table_message_payload(message):
    return {
        "id": message.id,
        "restaurantId": str(message.restaurant_id) if message.restaurant_id else None,
        "deviceId": str(message.device_id) if message.device_id else None,
        "tableNumber": message.table_number,
        "table_number": message.table_number,
        "tableName": message.table_name,
        "table_name": message.table_name,
        "type": message.type,
        "message": message.message,
        "status": message.status,
        "createdAt": message.created_at.isoformat() if message.created_at else None,
        "created_at": message.created_at.isoformat() if message.created_at else None,
        "updatedAt": message.updated_at.isoformat() if message.updated_at else None,
    }


def _ids_from_payload(data):
    raw_ids = data.get("ids") or data.get("messageIds") or data.get("message_ids") or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    return [value for value in raw_ids if value not in (None, "")]


def _same_restaurant_filter(restaurant_id):
    if restaurant_id is None:
        return Q(restaurant__isnull=True)
    return Q(restaurant_id=restaurant_id)


def _broadcast_service_alert(message):
    if not message.restaurant_id:
        return
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        async_to_sync(get_channel_layer().group_send)(
            f"restaurant_{message.restaurant_id}",
            {
                "type": "service_alert",
                "alert": _table_message_payload(message),
            },
        )
    except Exception as exc:
        print(f"Table message service alert broadcast failed (non-fatal): {exc}")


def _promote_next_queued_assistance(restaurant_id):
    queued = (
        TableMessage.objects.select_for_update()
        .filter(
            _same_restaurant_filter(restaurant_id),
            type__in=["assistance", "call_waiter"],
            status="queued",
        )
        .order_by("created_at", "id")
        .first()
    )
    if not queued:
        return None
    queued.status = "pending"
    queued.save(update_fields=["status", "updated_at"])
    return queued


@transaction.atomic
def resolve_visit_requests(session):
    messages = session.table_requests.select_for_update().filter(
        type__in=['assistance', 'call_waiter', 'cash_payment'], status__in=['pending', 'queued', 'acknowledged'])
    rows = list(messages)
    if not rows:
        return
    messages.update(status='resolved', updated_at=timezone.now())
    for row in rows:
        if row.type != 'cash_payment' and row.status != 'queued':
            promoted = _promote_next_queued_assistance(row.restaurant_id)
            if promoted:
                transaction.on_commit(lambda message=promoted: _broadcast_service_alert(message), robust=True)


class DailyStatsAPIView(APIView):
    permission_classes = [IsRestaurantManager]

    def get(self, request):
        today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)
        queryset = _order_queryset(request).filter(created_time__gte=today_start, created_time__lt=today_end)
        active_queryset = queryset.exclude(status__in=["cancelled", "canceled"])
        paid_queryset = active_queryset.filter(PAID_ORDER_FILTER)

        revenue = _to_decimal(paid_queryset.aggregate(total=Sum(RECORDED_AMOUNT))["total"])
        orders_count = active_queryset.count()
        table_service = service_sales(restaurant_ids_for_request(request), today_start, today_end)
        revenue += _to_decimal(table_service[0])
        orders_count += table_service[1]
        average_order_value = revenue / orders_count if orders_count else Decimal("0.00")
        active_staff = ChefStaff.objects.filter(restaurant_id__in=restaurant_ids_for_request(request), action__in=WORKING_STAFF_ACTIONS).count()

        return Response({
            "totalRevenue": float(revenue),
            "total_revenue": float(revenue),
            "revenue": float(revenue),
            "totalOrders": orders_count,
            "total_orders": orders_count,
            "orders": orders_count,
            "ordersCount": orders_count,
            "averageOrderValue": float(average_order_value),
            "average_order_value": float(average_order_value),
            "aov": float(average_order_value),
            "activeStaff": active_staff,
            "active_staff": active_staff,
        })


class SalesAnalyticsAPIView(APIView):
    permission_classes = [IsRestaurantManager]

    def get(self, request):
        now = timezone.now()
        start = _safe_datetime(request.query_params.get("startDate") or request.query_params.get("start_date"), now - timedelta(days=13))
        end = _safe_datetime(request.query_params.get("endDate") or request.query_params.get("end_date"), now)
        if end < start:
            start, end = end, start

        same_day = timezone.localtime(start).date() == timezone.localtime(end).date()
        trunc = TruncHour if same_day else TruncDay
        label_format = "%H:00" if same_day else "%d %b"

        rows = (
            _order_queryset(request)
            .filter(created_time__gte=start, created_time__lte=end)
            .exclude(status__in=["cancelled", "canceled"])
            .annotate(period=trunc("created_time"))
            .values("period")
            .annotate(
                revenue=Sum(RECORDED_AMOUNT, filter=PAID_ORDER_FILTER),
                orders=Count("id"),
            )
            .order_by("period")
        )
        periods = {row["period"]: (_to_decimal(row["revenue"]), row["orders"]) for row in rows}
        table_service = service_sales_by_period(restaurant_ids_for_request(request), start, end, trunc)
        for period, (money, count) in table_service.items():
            known = periods.get(period, (Decimal("0.00"), 0))
            periods[period] = (known[0] + _to_decimal(money), known[1] + count)

        labels = []
        revenue = []
        orders = []
        chart_rows = []
        for key in sorted(periods):
            period = timezone.localtime(key)
            label = period.strftime(label_format)
            total_revenue = float(periods[key][0])
            total_orders = periods[key][1]
            labels.append(label)
            revenue.append(total_revenue)
            orders.append(total_orders)
            chart_rows.append({
                "label": label,
                "date": period.isoformat(),
                "revenue": total_revenue,
                "orders": total_orders,
            })

        return Response({
            "labels": labels,
            "revenue": revenue,
            "orders": orders,
            "data": chart_rows,
            "sales": chart_rows,
        })


class LeadsAPIView(APIView):
    permission_classes = [IsRestaurantManager]

    def get(self, request, identifier="default"):
        queryset = Lead.objects.select_related("restaurant").filter(
            restaurant_id__in=restaurant_ids_for_request(request)
        ).order_by("-last_seen")
        if identifier and identifier != "default":
            queryset = queryset.filter(restaurant_id=identifier) if identifier.isdecimal() else queryset.none()
        return Response({"leads": [_lead_payload(lead) for lead in queryset]})

    def patch(self, request, identifier):
        try:
            lead = Lead.objects.get(pk=identifier, restaurant_id__in=restaurant_ids_for_request(request))
        except (Lead.DoesNotExist, ValueError):
            return Response({"error": "Lead not found"}, status=status.HTTP_404_NOT_FOUND)

        allowed_statuses = {choice[0] for choice in Lead.STATUS_CHOICES}
        next_status = request.data.get("status")
        if next_status is not None:
            if next_status not in allowed_statuses:
                return Response({"error": "Invalid lead status"}, status=status.HTTP_400_BAD_REQUEST)
            lead.status = next_status

        if "notes" in request.data:
            lead.notes = str(request.data.get("notes") or "")
        if "tags" in request.data:
            tags = request.data.get("tags")
            lead.tags = tags if isinstance(tags, list) else []

        lead.save()
        return Response(_lead_payload(lead))

    def put(self, request, identifier):
        return self.patch(request, identifier)


class TableMessagesAPIView(APIView):
    """Guests may send a message; only the restaurant's team may read or change them."""

    def get_authenticators(self):
        # A stale token on a guest's phone must not stop them calling a waiter.
        if self.request is not None and self.request.method == "POST" and self.request.headers.get("X-Guest-Session-Token"):
            return []
        return super().get_authenticators()

    def get_permissions(self):
        return [AllowAny() if self.request.method == "POST" else IsFloorTeam()]

    def _message_queryset(self, request, identifier=None):
        queryset = TableMessage.objects.select_related("restaurant", "device").order_by("-created_at")
        queryset = queryset.filter(restaurant_id__in=restaurant_ids_for_request(request))
        if identifier:
            queryset = queryset.filter(pk=identifier)
        return queryset

    def get(self, request, identifier=None):
        queryset = self._message_queryset(request, identifier)
        if identifier:
            message = queryset.first()
            if not message:
                return Response({"error": "Table message not found"}, status=status.HTTP_404_NOT_FOUND)
            return Response(_table_message_payload(message))
        return Response([_table_message_payload(message) for message in queryset[:250]])

    def post(self, request, identifier=None):
        if identifier:
            raise MethodNotAllowed(request.method)
        table_number = request.data.get("tableNumber") or request.data.get("table_number")
        table_name = str(request.data.get("tableName") or request.data.get("table_name") or "").strip()
        device_id = request.data.get("deviceId") or request.data.get("device_id")
        restaurant_id = request.data.get("restaurantId") or request.data.get("restaurant_id")

        guest = guest_session_for(request)
        if guest:
            device = guest.device
            restaurant = device.restaurant
            if (device_id and str(device_id) != str(device.pk)) or (restaurant_id and str(restaurant_id) != str(restaurant.pk)):
                return Response({"error": "Your guest session does not belong to this table."}, status=status.HTTP_403_FORBIDDEN)
            if device.action != 'active' or restaurant.status != 'active' or restaurant.ordering_mode == Restaurant.OrderingMode.STAFF:
                return Response({"error": "Please ask a team member for help."}, status=status.HTTP_403_FORBIDDEN)
            table_name, table_number = device.table_name, device.table_number
        else:
            allowed_ids = restaurant_ids_for_request(request)
            if not allowed_ids:
                return Response({"error": "Scan your table QR code to continue."}, status=status.HTTP_403_FORBIDDEN)
            tables = Device.objects.filter(restaurant_id__in=allowed_ids, action='active').select_related('restaurant')
            if device_id:
                tables = tables.filter(pk=int(device_id)) if str(device_id).isdecimal() and len(str(device_id)) <= 18 else tables.none()
            elif table_number:
                tables = tables.filter(table_number=table_number)
            elif table_name:
                tables = tables.filter(table_name=table_name)
            else:
                tables = tables.none()
            device = tables.first()
            if not device:
                return Response({"error": "Table not found."}, status=status.HTTP_404_NOT_FOUND)
            restaurant = device.restaurant

        try:
            parsed_table_number = int(table_number) if table_number not in (None, "") else None
        except (TypeError, ValueError):
            parsed_table_number = None

        message_type = str(request.data.get("type") or "chat").lower()
        if message_type not in {choice[0] for choice in TableMessage.TYPE_CHOICES}:
            message_type = "chat"
        message_text = str(request.data.get("message") or "").strip()[:2000]
        if guest and message_type == "cash_payment":
            try:
                order_id = int(json.loads(message_text)["orderId"])
            except (TypeError, ValueError, KeyError):
                return Response({"error": "An order ID is required."}, status=status.HTTP_400_BAD_REQUEST)
            if not Order.objects.filter(pk=order_id, guest_session=guest, device=device, restaurant=restaurant).exists():
                return Response({"error": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
            message_text = json.dumps({"orderId": order_id})

        status_value = str(request.data.get("status") or "pending").lower()
        if guest:
            status_value = "pending"
        if status_value == "unread":
            status_value = "pending"
        if status_value not in {choice[0] for choice in TableMessage.STATUS_CHOICES}:
            status_value = "pending"

        is_assistance = message_type in {"assistance", "call_waiter"}
        with transaction.atomic():
            Device.objects.select_for_update().get(pk=device.pk)
            if guest and message_type == "cash_payment":
                existing = TableMessage.objects.filter(device=device, restaurant=restaurant, type=message_type,
                                                       message=message_text, status="pending").first()
                if existing:
                    return Response(_table_message_payload(existing))
            if is_assistance:
                active_request = (
                    TableMessage.objects.select_for_update()
                    .filter(
                        _same_restaurant_filter(getattr(restaurant, "id", None)),
                        type__in=["assistance", "call_waiter"],
                        status__in=["pending", "queued", "acknowledged"],
                    )
                    .filter(device=device)
                    .order_by("created_at")
                    .first()
                )
                if active_request:
                    return Response(
                        {
                            "error": "already_requested",
                            "status": active_request.status,
                            "message": "This table already has an active assistance request",
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                pending_count = TableMessage.objects.filter(
                    _same_restaurant_filter(getattr(restaurant, "id", None)),
                    type__in=["assistance", "call_waiter"],
                    status__in=["pending", "acknowledged"],
                ).count()
                status_value = "queued" if pending_count >= 3 else "pending"

            message = TableMessage.objects.create(
                guest_session=guest, restaurant=restaurant,
                device=device,
                table_number=parsed_table_number,
                table_name=table_name or getattr(device, "table_name", "") or (f"Table {parsed_table_number}" if parsed_table_number else "Table"),
                type=message_type,
                message=message_text,
                status=status_value,
            )

        payload = _table_message_payload(message)
        if is_assistance:
            payload["queued"] = message.status == "queued"
            if message.status == "queued":
                payload["queuePosition"] = TableMessage.objects.filter(
                    _same_restaurant_filter(message.restaurant_id),
                    type__in=["assistance", "call_waiter"],
                    status="queued",
                    created_at__lte=message.created_at,
                ).count()
            else:
                _broadcast_service_alert(message)
        return Response(payload, status=status.HTTP_201_CREATED)

    def patch(self, request, identifier=None):
        queryset = self._message_queryset(request, identifier)
        if not identifier:
            ids = _ids_from_payload(request.data)
            if ids:
                queryset = queryset.filter(pk__in=ids)
            else:
                table_number = request.data.get("tableNumber") or request.data.get("table_number")
                if table_number not in (None, ""):
                    queryset = queryset.filter(table_number=table_number)
                else:
                    return Response({"error": "ids, tableNumber, or message id is required"}, status=status.HTTP_400_BAD_REQUEST)

        next_status = str(request.data.get("status") or "acknowledged").lower()
        if next_status == "unread":
            next_status = "pending"
        if next_status not in {choice[0] for choice in TableMessage.STATUS_CHOICES}:
            return Response({"error": "Invalid table message status"}, status=status.HTTP_400_BAD_REQUEST)

        messages = list(queryset)
        if identifier and not messages:
            return Response({"error": "Table message not found"}, status=status.HTTP_404_NOT_FOUND)
        promoted = []
        with transaction.atomic():
            updated = queryset.update(status=next_status, updated_at=timezone.now())
            if next_status == "resolved":
                restaurant_ids = {
                    message.restaurant_id
                    for message in messages
                    if message.type in {"assistance", "call_waiter"}
                }
                for restaurant_id in restaurant_ids:
                    next_message = _promote_next_queued_assistance(restaurant_id)
                    if next_message:
                        promoted.append(next_message)
        for message in promoted:
            _broadcast_service_alert(message)
        return Response({"updated": updated, "status": next_status})

    def put(self, request, identifier=None):
        return self.patch(request, identifier)

    def delete(self, request, identifier=None):
        queryset = self._message_queryset(request, identifier)
        if not identifier:
            ids = _ids_from_payload(request.data)
            if ids:
                queryset = queryset.filter(pk__in=ids)
            else:
                table_number = request.data.get("tableNumber") or request.data.get("table_number")
                if table_number not in (None, ""):
                    queryset = queryset.filter(table_number=table_number)
                else:
                    return Response({"error": "ids, tableNumber, or message id is required"}, status=status.HTTP_400_BAD_REQUEST)

        deleted_count, _ = queryset.delete()
        return Response({"deleted": deleted_count}, status=status.HTTP_200_OK)


class SeedMultiLocationAPIView(APIView):
    permission_classes = [IsRestaurantManager]

    def post(self, request):
        restaurant_count = Restaurant.objects.count()
        return Response({
            "ok": True,
            "seeded": restaurant_count == 0,
            "restaurants": restaurant_count,
            "message": "Multi-location seed compatibility endpoint is available.",
        })


class EnsureLocationMetricsAPIView(APIView):
    permission_classes = [IsRestaurantManager]

    def post(self, request):
        restaurant_ids = restaurant_ids_for_request(request)
        orders = Order.objects.filter(restaurant_id__in=restaurant_ids)
        devices = Device.objects.filter(restaurant_id__in=restaurant_ids)
        paid_orders = orders.filter(PAID_ORDER_FILTER)
        revenue = _to_decimal(paid_orders.aggregate(total=Sum(RECORDED_AMOUNT))["total"])

        return Response({
            "ok": True,
            "metricsEnsured": True,
            "restaurants": len(restaurant_ids),
            "orders": orders.count(),
            "devices": devices.count(),
            "revenue": float(revenue),
        })
