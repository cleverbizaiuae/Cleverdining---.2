import csv
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsOwnerRole, IsSuperAdmin
from order.models import Order
from restaurant.models import Restaurant

from .models import Customer, CustomerRestaurantLink, GameScore, LoyaltyTransaction
from .schema_guard import ensure_customer_intelligence_schema


def _pick(data, *keys, default=None):
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return default


def _restaurant_from_value(value):
    if value in (None, ""):
        return None
    return Restaurant.objects.filter(pk=value).first()


def _money(value):
    try:
        return Decimal(str(value or "0")).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _points(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _compute_tier(lifetime_points: int) -> str:
    if lifetime_points >= 5000:
        return "platinum"
    if lifetime_points >= 2000:
        return "gold"
    if lifetime_points >= 500:
        return "silver"
    return "bronze"


def _customer_payload(customer: Customer):
    return {
        "id": str(customer.id),
        "phone": customer.phone,
        "name": customer.name,
        "email": customer.email,
        "restaurantId": str(customer.restaurant_id) if customer.restaurant_id else None,
        "loyaltyPoints": customer.loyalty_points,
        "lifetimePoints": customer.lifetime_points,
        "totalSpent": str(customer.total_spent),
        "totalOrders": customer.total_orders,
        "tier": customer.tier,
        "notes": customer.notes,
        "createdAt": customer.created_at.isoformat() if customer.created_at else None,
        "updatedAt": customer.updated_at.isoformat() if customer.updated_at else None,
    }


def _restaurant_link_payload(link: CustomerRestaurantLink):
    return {
        "id": str(link.id),
        "customerId": str(link.customer_id),
        "restaurantId": str(link.restaurant_id),
        "restaurantName": link.restaurant_name or link.restaurant.resturent_name,
        "visitCount": link.visit_count,
        "totalSpent": str(link.total_spent),
        "firstVisit": link.first_visit.isoformat() if link.first_visit else None,
        "lastVisit": link.last_visit.isoformat() if link.last_visit else None,
    }


def _loyalty_transaction_payload(entry: LoyaltyTransaction):
    return {
        "id": str(entry.id),
        "customerId": str(entry.customer_id),
        "restaurantId": str(entry.restaurant_id) if entry.restaurant_id else None,
        "restaurantName": entry.restaurant_name,
        "orderId": str(entry.order_id) if entry.order_id else None,
        "points": entry.points,
        "type": entry.type,
        "description": entry.description,
        "createdAt": entry.created_at.isoformat() if entry.created_at else None,
    }


def _game_score_payload(score: GameScore, *, include_contact=False):
    return {
        "id": str(score.id),
        "playerName": score.player_name,
        **({"phone": score.phone, "customerId": str(score.customer_id) if score.customer_id else None}
           if include_contact else {}),
        "gameType": score.game_type,
        "score": score.score,
        "restaurantId": str(score.restaurant_id) if score.restaurant_id else None,
        "createdAt": score.created_at.isoformat() if score.created_at else None,
    }


def _touch_restaurant_link(customer: Customer, restaurant: Restaurant | None):
    if not restaurant:
        return None
    link, created = CustomerRestaurantLink.objects.select_for_update().get_or_create(
        customer=customer,
        restaurant=restaurant,
        defaults={
            "restaurant_name": restaurant.resturent_name,
        },
    )
    if not created:
        link.visit_count += 1
        link.restaurant_name = restaurant.resturent_name
        link.last_visit = timezone.now()
        link.save(update_fields=["visit_count", "restaurant_name", "last_visit"])
    return link


def lookup_or_create_customer(phone: str, name: str, restaurant: Restaurant | None, *, visit=True):
    normalized_phone = str(phone or "").strip()
    normalized_name = str(name or "Guest").strip() or "Guest"
    if not normalized_phone:
        raise ValueError("phone is required")

    customer, created = Customer.objects.select_for_update().get_or_create(
        phone=normalized_phone,
        defaults={'name': normalized_name, 'restaurant': restaurant, 'tier': _compute_tier(0)},
    )
    if not created:
        fields_to_update = []
        if normalized_name != "Guest" and customer.name == "Guest":
            customer.name = normalized_name
            fields_to_update.append("name")
        if restaurant and not customer.restaurant_id:
            customer.restaurant = restaurant
            fields_to_update.append("restaurant")
        if fields_to_update:
            fields_to_update.append("updated_at")
            customer.save(update_fields=fields_to_update)
    if visit:
        _touch_restaurant_link(customer, restaurant)
    elif restaurant:
        CustomerRestaurantLink.objects.get_or_create(customer=customer, restaurant=restaurant,
            defaults={'visit_count': 0, 'restaurant_name': restaurant.resturent_name})
    return customer, created


def earn_points(
    customer: Customer,
    points: int,
    *,
    restaurant: Restaurant | None,
    description: str,
    transaction_type: str,
    order: Order | None = None,
    amount: Decimal | None = None,
    count_order: bool = False,
):
    customer.loyalty_points += points
    customer.lifetime_points += max(points, 0)
    customer.tier = _compute_tier(customer.lifetime_points)
    if count_order:
        customer.total_orders += 1
        customer.total_spent += amount or Decimal("0.00")
    customer.save(
        update_fields=[
            "loyalty_points",
            "lifetime_points",
            "tier",
            "total_orders",
            "total_spent",
            "updated_at",
        ]
    )

    if restaurant and count_order:
        link = CustomerRestaurantLink.objects.select_for_update().filter(
            customer=customer,
            restaurant=restaurant,
        ).first()
        if link:
            link.total_spent += amount or Decimal("0.00")
            link.save(update_fields=["total_spent", "last_visit"])

    return LoyaltyTransaction.objects.create(
        customer=customer,
        restaurant=restaurant,
        restaurant_name=restaurant.resturent_name if restaurant else None,
        order=order,
        points=points,
        type=transaction_type,
        description=description,
    )


def crm_restaurant(request):
    if request.user.role == 'owner':
        restaurants = Restaurant.objects.filter(owner=request.user)
    else:
        restaurants = Restaurant.objects.filter(chefstaffs__user=request.user, chefstaffs__action='active')
    selected = request.query_params.get('restaurantId') or request.query_params.get('restaurant_id')
    if selected:
        restaurants = restaurants.filter(pk=serializers.IntegerField(min_value=1).run_validation(selected))
    restaurant = restaurants.first()
    if not restaurant:
        raise PermissionDenied('Select a restaurant you manage.')
    return restaurant


def crm_customers(restaurant):
    return Customer.objects.filter(
        Q(restaurant=restaurant) | Q(restaurant_links__restaurant=restaurant)
    ).distinct()


def crm_customer_payload(customer, restaurant):
    data = _customer_payload(customer)
    if customer.restaurant_id != restaurant.pk:
        data['notes'] = None
    return data


class CrmCustomerListAPIView(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]
    export = False

    def get(self, request):
        ensure_customer_intelligence_schema()
        restaurant = crm_restaurant(request)
        queryset = crm_customers(restaurant).order_by('-created_at')
        if not self.export:
            return Response([crm_customer_payload(customer, restaurant) for customer in queryset])
        contacts = {row.customer_id: row for row in CustomerRestaurantLink.objects.filter(restaurant=restaurant)}
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="customers.csv"'
        response['Cache-Control'] = 'no-store'
        writer = csv.writer(response)
        writer.writerow(['Name', 'Email', 'Phone', 'Email opt-in', 'Phone opt-in'])
        for customer in queryset.iterator():
            link = contacts.get(customer.pk)
            email_opt_in = bool(link and link.allow_email_export)
            phone_opt_in = bool(link and link.allow_phone_export)
            writer.writerow([csv_cell(customer.name), csv_cell(customer.email) if email_opt_in else '',
                             csv_cell(customer.phone) if phone_opt_in else '', email_opt_in, phone_opt_in])
        return response


def csv_cell(value):
    value = value or ''
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


class SuperCrmCustomerListAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def get(self, request):
        ensure_customer_intelligence_schema()
        customers = Customer.objects.select_related("restaurant").order_by("-created_at")
        links = CustomerRestaurantLink.objects.select_related("restaurant").filter(
            customer_id__in=[customer.id for customer in customers]
        ).order_by("-last_visit")
        links_by_customer: dict[str, list[dict]] = {}
        for link in links:
            links_by_customer.setdefault(str(link.customer_id), []).append(_restaurant_link_payload(link))

        payload = []
        for customer in customers:
            row = _customer_payload(customer)
            row["restaurantLinks"] = links_by_customer.get(str(customer.id), [])
            payload.append(row)
        return Response(payload, status=status.HTTP_200_OK)


class CrmProfileUpdate(serializers.Serializer):
    gender = serializers.CharField(max_length=40, required=False, allow_blank=True)
    tagOverride = serializers.CharField(source='tag_override', max_length=50, required=False, allow_blank=True)
    dietary = serializers.CharField(max_length=500, required=False, allow_blank=True)
    profileNotes = serializers.CharField(source='profile_notes', max_length=1000, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    name = serializers.CharField(max_length=100, required=False)
    email = serializers.EmailField(allow_blank=True, required=False)
    allowEmailExport = serializers.BooleanField(required=False, source='allow_email_export')
    allowPhoneExport = serializers.BooleanField(required=False, source='allow_phone_export')


class CrmCustomerDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def get(self, request, customer_id):
        ensure_customer_intelligence_schema()
        restaurant = crm_restaurant(request)
        customer = get_object_or_404(crm_customers(restaurant), pk=customer_id)
        return Response(self.details(customer, restaurant))

    def details(self, customer, restaurant):
        link = CustomerRestaurantLink.objects.filter(customer=customer, restaurant=restaurant).first()
        loyalty_transactions = LoyaltyTransaction.objects.filter(customer=customer, restaurant=restaurant).order_by("-created_at")
        payload = crm_customer_payload(customer, restaurant)
        payload["restaurantLinks"] = [_restaurant_link_payload(link)] if link else []
        payload["loyaltyTransactions"] = [_loyalty_transaction_payload(entry) for entry in loyalty_transactions]
        payload['sources'] = [label for label, present in (
            ('Paid order', loyalty_transactions.filter(type='earn_order').exists()),
            ('Game', GameScore.objects.filter(customer=customer, restaurant=restaurant).exists())) if present]
        payload.update(gender=link.gender if link else '', tagOverride=link.tag_override if link else '',
                       automaticTag='Returning' if link and link.visit_count > 1 else 'New',
                       dietary=link.dietary if link else '', profileNotes=link.profile_notes if link else '')
        payload["allowEmailExport"] = bool(link and link.allow_email_export)
        payload["allowPhoneExport"] = bool(link and link.allow_phone_export)
        payload["gameScores"] = [_game_score_payload(score) for score in GameScore.objects.filter(
            customer=customer, restaurant=restaurant,
        ).order_by('-score', '-created_at')[:5]]
        return payload

    @transaction.atomic
    def patch(self, request, customer_id):
        ensure_customer_intelligence_schema()
        restaurant = crm_restaurant(request)
        allowed = crm_customers(restaurant).values('pk')
        customer = get_object_or_404(Customer.objects.select_for_update().filter(pk__in=allowed), pk=customer_id)
        data = CrmProfileUpdate(data=request.data)
        data.is_valid(raise_exception=True)
        fields = data.validated_data.copy()
        consent = {key: fields.pop(key) for key in ('allow_email_export', 'allow_phone_export', 'gender', 'tag_override', 'dietary', 'profile_notes') if key in fields}
        if fields:
            if customer.restaurant_id != restaurant.pk:
                raise PermissionDenied('Only the primary restaurant can edit this profile.')
            for key, value in fields.items():
                setattr(customer, key, value)
            customer.save(update_fields=[*fields, 'updated_at'])
        if consent:
            link, _ = CustomerRestaurantLink.objects.get_or_create(
                customer=customer, restaurant=restaurant, defaults={'visit_count': 0},
            )
            for key, value in consent.items():
                setattr(link, key, value)
            link.save(update_fields=list(consent))
        return Response(self.details(customer, restaurant))


@transaction.atomic
def record_paid_guest_visit(order_id):
    order = Order.objects.select_for_update().filter(pk=order_id, payment_status='paid').exclude(status='cancelled').first()
    if not order or not order.guest_session_id:
        return None
    existing = LoyaltyTransaction.objects.filter(order=order, type__in=['earn_order', 'refund']).first()
    if existing and existing.type == 'earn_order':
        return existing
    contact = order.guest_session.contact
    if contact.get('consent') is not True or not contact.get('phone') or order.total_price <= 0:
        return None
    customer, _ = lookup_or_create_customer(contact['phone'], contact.get('name'), order.restaurant)
    if not customer.email and contact.get('email'):
        customer.email = contact['email']
        customer.save(update_fields=['email', 'updated_at'])
    return earn_points(
        customer, max(1, int(order.total_price)), restaurant=order.restaurant,
        description=f'Paid order #{order.pk}', transaction_type='earn_order', order=order,
        amount=order.total_price, count_order=True,
    )


class LoyaltyEarnAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        from .qr_access import guest_session_for
        session = guest_session_for(request)
        if not session:
            raise PermissionDenied('Open your table session first.')
        order_id = serializers.IntegerField(min_value=1).run_validation(_pick(request.data, 'orderId', 'order_id'))
        order = get_object_or_404(Order, pk=order_id, guest_session=session, restaurant=session.device.restaurant)
        entry = record_paid_guest_visit(order.pk)
        if not entry:
            return Response({'detail': 'A paid order with a saved guest contact is required.'}, status=409)
        return Response(
            {
                "customer": _customer_payload(entry.customer),
                "transaction": _loyalty_transaction_payload(entry),
            }
        )


class RedemptionInput(serializers.Serializer):
    requestId = serializers.UUIDField()
    customerId = serializers.UUIDField()
    points = serializers.IntegerField(min_value=1, max_value=2147483647)
    description = serializers.CharField(max_length=250)


class LoyaltyRedeemAPIView(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    @transaction.atomic
    def post(self, request):
        form = RedemptionInput(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        restaurant = crm_restaurant(request)
        customer = get_object_or_404(Customer.objects.select_for_update().filter(
            pk__in=crm_customers(restaurant).values('pk')), pk=data['customerId'])
        points = data['points']
        entry = LoyaltyTransaction.objects.filter(request_id=data['requestId']).first()
        if entry:
            if (entry.customer_id != customer.pk or entry.restaurant_id != restaurant.pk or
                    entry.points != -points or entry.description != data['description']):
                return Response({'detail': 'Request ID already used.'}, status=409)
        else:
            if customer.loyalty_points < points:
                return Response({'detail': 'Insufficient points.'}, status=400)
            customer.loyalty_points -= points
            customer.save(update_fields=['loyalty_points', 'updated_at'])
            entry = LoyaltyTransaction.objects.create(
                request_id=data['requestId'], customer=customer, restaurant=restaurant,
                restaurant_name=restaurant.resturent_name, points=-points, type='redeem', description=data['description'])
        return Response({'transaction': _loyalty_transaction_payload(entry),
                         'discountValue': str((Decimal(points) / 20).quantize(Decimal('0.01')))})


class LoyaltyHistoryAPIView(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def get(self, request, customer_id):
        restaurant = crm_restaurant(request)
        customer = get_object_or_404(crm_customers(restaurant), pk=customer_id)
        entries = LoyaltyTransaction.objects.filter(customer=customer, restaurant=restaurant)
        return Response([_loyalty_transaction_payload(entry) for entry in entries])


def game_location(request):
    from .qr_access import guest_session_for, qr_restaurants
    session = guest_session_for(request)
    requested = request.data.get('restaurantId') or request.data.get('restaurant_id')
    if (not session or session.device.action != 'active' or
            (requested and str(requested) != str(session.device.restaurant_id)) or
            not qr_restaurants().filter(pk=session.device.restaurant_id).exists()):
        raise PermissionDenied('Open this restaurant’s table session first.')
    return session.device.restaurant


class PlayerRegistration(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @transaction.atomic
    def post(self, request):
        restaurant = game_location(request)
        name = serializers.CharField(max_length=100).run_validation(request.data.get('name'))
        phone = serializers.RegexField(r'^[+()0-9 .-]{8,32}$').run_validation(request.data.get('phone'))
        customer, _ = lookup_or_create_customer(phone, name, restaurant, visit=False)
        return Response({'id': customer.pk})


class GameScoreAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ensure_customer_intelligence_schema()
        player_name = str(_pick(request.data, "playerName", "player_name", default="Guest") or "Guest").strip() or "Guest"
        phone = str(_pick(request.data, "phone", default="") or "").strip()
        score_value = max(0, _points(_pick(request.data, "score", default=0)))
        game_type = str(_pick(request.data, "gameType", "game_type", default="snake") or "snake").strip() or "snake"
        restaurant = game_location(request)
        if not 0 < score_value <= 2147483647 or len(game_type) > 30 or len(player_name) > 100 or len(phone) > 32:
            return Response({'detail': 'Check the player and score.'}, status=400)

        with transaction.atomic():
            score = GameScore.objects.create(
                player_name=player_name,
                phone=phone or None,
                score=score_value,
                game_type=game_type,
                restaurant=restaurant,
            )
            if phone and len(phone) >= 8:
                customer, _ = lookup_or_create_customer(phone, player_name, restaurant, visit=False)
                score.customer = customer
                score.save(update_fields=["customer"])
                bonus_points = 10 + min(50, (score_value // 100) * 5)
                earn_points(
                    customer,
                    bonus_points,
                    restaurant=restaurant,
                    description=f"Game bonus: {score_value} points in {game_type}",
                    transaction_type="earn_game",
                )

        return Response(_game_score_payload(score, include_contact=True), status=status.HTTP_201_CREATED)


class GameLeaderboardAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        ensure_customer_intelligence_schema()
        queryset = GameScore.objects.select_related("customer", "restaurant").order_by("-score", "-created_at")
        location = request.query_params.get('restaurantId')
        if location:
            queryset = queryset.filter(restaurant_id=serializers.IntegerField(min_value=1).run_validation(location))
        game_type = request.query_params.get("gameType") or request.query_params.get("game_type")
        if game_type:
            queryset = queryset.filter(game_type=game_type)
        limit = min(max(_points(request.query_params.get("limit", 50)), 1), 200)
        return Response([_game_score_payload(score) for score in queryset[:limit]], status=status.HTTP_200_OK)
