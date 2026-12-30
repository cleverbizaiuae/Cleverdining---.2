from datetime import datetime, time, timedelta, timezone as utc
from decimal import Decimal
from math import ceil
from collections import defaultdict

from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from item.models import Item
from .models import Restaurant
from .inventory_email import email_ready, send_digest_if_due
from .inventory_photos import generate_photo, image_ready
from .inventory_access import (
    ALERT_TYPES, DEFAULTS, NOT_IN_PLAN, Tracking, day_start, entitled, module_active, sync_tracking, zone_for,
)
from .inventory_models import (
    InventoryBatch, InventoryCategory, InventoryCount, InventoryDeduction, InventoryMaterial, InventoryMovement,
    InventoryOrderDeduction, InventoryPurchase, InventoryPurchaseLine, InventoryRecipe, InventoryRecipeLine,
    InventoryRecipeOption, InventorySupplier, InventoryUntrackedItem,
)
from .inventory_stock import (
    CENT, DISH_MOVEMENTS, USAGE_TYPES, ZERO, InventoryConflict, Type, code, consume, converted, correct_deduction, daily_usage,
    lock_stock, minimums_for, prepare_batch, receive, record_dish, refresh_cost,
)
from .inventory_tracking import (
    accuracy_data, accuracy_status, after_change, count_due, latest_counts, missing_recipes, readiness, reconcile_if_due,
    record_count, reserved_stock, resolve_unpaid, set_alert_state, start_tracking, stock_summary, tracking_data,
    unpaid_data, unpaid_orders,
)


MANAGERS = {'owner', 'manager'}
OPERATORS = MANAGERS | {'chef', 'bartender'}
REPORT_TYPES = {'stock', 'low-stock', 'valuation', 'history', 'purchases', 'supplier-purchases', 'usage', 'waste', 'expenses', 'expiry',
                'dishes', 'variance', 'counts'}
# What a manager can still read or do while the module is off or tracking has not started
# is decided in InventoryView.initial.
MANAGER_ONLY = {'settings', 'suppliers', 'categories', 'material-archive', 'prices', 'recipes', 'dispositions', 'recipe-deductions',
                'image-generation', 'setup', 'start-tracking', 'unpaid-orders', 'untracked-items'}


def quantity(**kwargs):
    return serializers.DecimalField(max_digits=14, decimal_places=4, min_value=ZERO, max_value=Decimal('1000000000'), **kwargs)


def cost(**kwargs):
    return serializers.DecimalField(max_digits=14, decimal_places=4, min_value=ZERO, **kwargs)


def text(limit, **kwargs):
    return serializers.CharField(max_length=limit, **kwargs)


class CategoryInput(serializers.Serializer):
    name = text(80)


class MaterialInput(serializers.Serializer):
    name = text(120)
    categoryId = serializers.UUIDField()
    unit = serializers.ChoiceField(choices=InventoryMaterial.Unit.choices)
    image = text(3000000, required=False, allow_blank=True)
    minimumQuantity = quantity(required=False)
    shelfLifeDays = serializers.IntegerField(min_value=0, max_value=3650, required=False, allow_null=True)
    station = serializers.ChoiceField(choices=InventoryMaterial.Station.choices, required=False)
    yieldPercent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal('0.01'), max_value=100, required=False)
    countFrequency = serializers.ChoiceField(choices=InventoryMaterial.CountFrequency.choices, required=False)
    preferredSupplierId = serializers.UUIDField(required=False, allow_null=True)

    def validate_image(self, value):
        if value and not value.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,', '/media/')):
            raise ValidationError('Choose a PNG, JPEG, or WebP image.')
        return value


class OpeningInput(MaterialInput):
    # Zero is a real opening count. Leave it out when the material has not been counted yet.
    initialQuantity = quantity(required=False, allow_null=True)
    initialUnitCost = cost(required=False, allow_null=True)
    initialExpiryDate = serializers.DateField(required=False, allow_null=True)


class StockInput(serializers.Serializer):
    quantity = quantity()
    reason = serializers.CharField(min_length=2, max_length=100)
    note = text(2000, required=False, default='', allow_blank=True)
    recordedAt = serializers.DateTimeField(required=False)

    def validate_quantity(self, value):
        if value <= ZERO:
            raise ValidationError('Enter a positive quantity.')
        return value


class DeliveryInput(StockInput):
    unitCost = cost(required=False, allow_null=True)
    purchaseDate = serializers.DateField(required=False)
    expiryDate = serializers.DateField(required=False, allow_null=True)
    supplierId = serializers.UUIDField(required=False, allow_null=True)


class UsageInput(StockInput):
    materialId = serializers.UUIDField()
    reason = serializers.ChoiceField(choices=list(USAGE_TYPES))


class CountInput(StockInput):
    countedQuantity = quantity()
    quantity = None


class SupplierInput(serializers.Serializer):
    name = text(160)
    contactPerson = text(160, required=False, allow_blank=True)
    phone = text(80, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    taxNumber = text(120, required=False, allow_blank=True)
    address = text(1000, required=False, allow_blank=True)
    notes = text(2000, required=False, allow_blank=True)


class PurchaseLineInput(serializers.Serializer):
    materialId = serializers.UUIDField()
    quantity = quantity()
    unitPrice = cost(required=False, allow_null=True)
    expiryDate = serializers.DateField(required=False, allow_null=True)

    def validate_quantity(self, value):
        if value <= ZERO:
            raise ValidationError('Enter a positive quantity.')
        return value


class PurchaseInput(serializers.Serializer):
    supplierId = serializers.UUIDField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=InventoryPurchase.Status.choices)
    purchaseDate = serializers.DateTimeField(required=False)
    taxAmount = cost(required=False, default=ZERO)
    discountAmount = cost(required=False, default=ZERO)
    note = text(2000, required=False, default='', allow_blank=True)
    lines = PurchaseLineInput(many=True, allow_empty=False, max_length=100)


class PriceLineInput(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    unitPrice = cost(allow_null=True)


class PricesInput(serializers.Serializer):
    lines = PriceLineInput(many=True, allow_empty=False, max_length=100)
    taxAmount = cost(required=False)
    discountAmount = cost(required=False)


class SettingsInput(serializers.Serializer):
    expirySoonDays = serializers.IntegerField(min_value=1, max_value=30, required=False)
    expiryWatchDays = serializers.IntegerField(min_value=8, max_value=90, required=False)
    lowStockMode = serializers.ChoiceField(choices=['minimum', 'average_usage'], required=False)
    digestTime = serializers.RegexField(r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$', required=False)
    alertTypes = serializers.ListField(child=serializers.ChoiceField(choices=ALERT_TYPES), max_length=len(ALERT_TYPES), required=False)
    costMethod = serializers.ChoiceField(choices=['average', 'last'], required=False)
    varianceThreshold = serializers.IntegerField(min_value=1, max_value=100, required=False)
    ownCategoryOnly = serializers.BooleanField(required=False)
    hideOutOfStock = serializers.BooleanField(required=False)
    alertEmails = serializers.ListField(child=serializers.EmailField(max_length=254), max_length=20, required=False)


class RecipeLineInput(serializers.Serializer):
    materialId = serializers.UUIDField()
    quantity = quantity()
    unit = serializers.ChoiceField(choices=InventoryMaterial.Unit.choices)


class RecipeInput(serializers.Serializer):
    itemId = serializers.IntegerField(min_value=1)
    ingredients = RecipeLineInput(many=True, max_length=100)


class DispositionInput(serializers.Serializer):
    disposition = serializers.ChoiceField(choices=['returned', 'recorded_as_waste'])
    source = serializers.ChoiceField(choices=['staff', 'qr'], required=False)
    note = serializers.CharField(min_length=3, max_length=2000)


class DishInput(serializers.Serializer):
    requestId = serializers.UUIDField()
    itemId = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=100)
    kind = serializers.ChoiceField(choices=list(DISH_MOVEMENTS))
    selectedOptions = serializers.DictField(child=text(40), required=False, default=dict)
    reason = text(100, required=False, default='', allow_blank=True)
    note = text(2000, required=False, default='', allow_blank=True)

    def validate(self, data):
        if data['kind'] == 'dropped' and not data['reason']:
            raise ValidationError({'reason': 'Enter what went wrong with the dish.'})
        return data


class PrepInput(serializers.Serializer):
    recipeId = serializers.UUIDField()
    quantity = quantity()
    note = text(2000, required=False, default='', allow_blank=True)

    def validate_quantity(self, value):
        if value <= ZERO:
            raise ValidationError('Enter a positive quantity.')
        return value


class UnpaidInput(serializers.Serializer):
    source = serializers.ChoiceField(choices=['staff', 'qr'])
    orderId = text(36)
    choice = serializers.ChoiceField(choices=['served', 'never_cooked'])
    note = text(2000, required=False, default='', allow_blank=True)


class UntrackedInput(serializers.Serializer):
    itemIds = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=1000)
    tracked = serializers.BooleanField()


class ReportInput(serializers.Serializer):
    type = serializers.ChoiceField(choices=sorted(REPORT_TYPES), default='history')
    materialId = serializers.UUIDField(required=False)
    categoryId = serializers.UUIDField(required=False)
    supplierId = serializers.UUIDField(required=False)
    staff = text(150, required=False, allow_blank=True)
    fromDate = serializers.DateField(required=False)
    toDate = serializers.DateField(required=False)


def validate(serializer, data, **kwargs):
    result = serializer(data=data, **kwargs)
    result.is_valid(raise_exception=True)
    return result.validated_data


def find(queryset, key):
    item = queryset.filter(pk=key).first()
    if not item:
        raise NotFound('This inventory record is unavailable.')
    return item


def material_rows(restaurant, archived=False):
    return InventoryMaterial.objects.filter(restaurant=restaurant, archived_at__isnull=not archived).select_related('category', 'preferred_supplier')


def supplier_rows(restaurant):
    return InventorySupplier.objects.filter(restaurant=restaurant, archived_at__isnull=True)


def number(value):
    return str(value) if value is not None else None


def actor_name(actor):
    return (actor.get_full_name() or actor.username) if actor else ''


def category_data(category):
    return {'id': category.pk, 'name': category.name}


def material_state(available, minimum):
    if available <= 0:
        return 'out_of_stock'
    return 'low_stock' if minimum > 0 and available <= minimum else 'normal'


def material_data(material, minimum=None, reserved=ZERO):
    minimum = material.minimum_quantity if minimum is None else minimum
    return {'station': material.station, 'yieldPercent': number(material.yield_percent), 'countFrequency': material.count_frequency,
            'lastCountedAt': material.last_counted_at, 'reservedQuantity': number(reserved),
            'lastPurchaseDate': material.last_purchase_date,
            'id': material.pk, 'name': material.name, 'unit': material.unit, 'image': material.image,
            'categoryId': material.category_id, 'category': material.category.name,
            'stockQuantity': number(material.stock_quantity), 'minimumQuantity': number(material.minimum_quantity),
            'effectiveMinimum': number(minimum), 'shelfLifeDays': material.shelf_life_days,
            'preferredSupplierId': material.preferred_supplier_id, 'status': 'negative_stock' if material.stock_quantity < 0 else material_state(material.stock_quantity - reserved, minimum)}


def batch_data(batch, config, manager, now):
    days = ceil((datetime.combine(batch.expiry_date, time.max, tzinfo=utc.utc) - now).total_seconds() / 86400) if batch.expiry_date else None
    expired = batch.expiry_date is not None and datetime.combine(batch.expiry_date, time.max, tzinfo=utc.utc) < now
    state = 'Used up' if batch.quantity_remaining <= 0 else 'Expired' if expired else (
        'Use soon' if days is not None and days <= config['expirySoonDays'] else
        'Watch' if days is not None and days <= config['expiryWatchDays'] else 'Fresh'
    )
    data = {'id': batch.pk, 'materialId': batch.material_id, 'material': batch.material.name,
            'categoryId': batch.material.category_id, 'unit': batch.material.unit, 'batchNumber': code('B', batch.pk),
            'quantityReceived': number(batch.quantity_received), 'quantityRemaining': number(batch.quantity_remaining),
            'purchaseDate': batch.purchase_date, 'expiryDate': batch.expiry_date, 'remainingDays': days, 'status': state}
    if manager:
        data.update(unitCost=number(batch.unit_cost), valueAtRisk=number(
            (batch.quantity_remaining * (batch.unit_cost or ZERO)).quantize(CENT) if state in ('Expired', 'Use soon', 'Watch') else ZERO,
        ))
    return data


def movement_data(entry, manager):
    linked = entry.deduction
    data = {'id': entry.pk, 'recordedAt': entry.recorded_at, 'material': entry.material.name, 'category': entry.material.category.name,
            'unit': entry.material.unit, 'type': entry.movement_type, 'reason': entry.reason, 'note': entry.note,
            'quantityChange': number(entry.quantity_change), 'quantityBefore': number(entry.quantity_before),
            'quantityAfter': number(entry.quantity_after), 'actor': actor_name(entry.actor),
            'batch': code('B', entry.batch_id) if entry.batch_id else '',
            'purchase': code('P', entry.batch.purchase_line.purchase_id) if entry.batch_id and entry.batch.purchase_line_id else '',
            'order': linked.order_id if linked else '', 'orderItem': linked.order_item_id if linked else None,
            'menuItem': linked.menu_item_id if linked else None,
            'table': linked.details.get('tableName', '') if linked else '',
            'payment': entry.payment_ref, 'dispositionQuantity': number(entry.disposition_quantity)}
    if manager:
        data.update(unitCost=number(entry.unit_cost), totalCost=number(entry.total_cost))
    return data


def count_data(count):
    return {'countedAt': count.created_at, 'material': count.material.name, 'unit': count.material.unit, 'kind': count.kind,
            'expected': number(count.expected), 'counted': number(count.counted), 'variance': number(count.variance),
            'variancePercent': number(count.variance_percent), 'high': count.high, 'actor': actor_name(count.actor), 'note': count.note}


def purchase_data(purchase, manager, detail=False):
    data = {'id': purchase.pk, 'purchaseNumber': code('P', purchase.pk), 'purchaseDate': purchase.purchase_date,
            'status': purchase.status, 'supplier': purchase.supplier.name if purchase.supplier else '',
            'supplierId': purchase.supplier_id, 'note': purchase.note, 'lineCount': purchase.lines.count(),
            'createdBy': actor_name(purchase.created_by), 'receivedBy': actor_name(purchase.received_by)}
    if manager:
        data.update(totalAmount=number(purchase.total), taxAmount=number(purchase.tax), discountAmount=number(purchase.discount),
                    pricesMissing=purchase.prices_missing)
    if detail:
        data['lines'] = [{'id': line.pk, 'materialId': line.material_id, 'material': line.material.name,
                          'quantity': number(line.quantity), 'expiryDate': line.expiry_date,
                          **({'unitPrice': number(line.unit_price)} if manager else {})} for line in purchase.lines.all()]
    return data


def supplier_data(supplier):
    purchases = InventoryPurchase.objects.filter(supplier=supplier).aggregate(
        count=Count('pk'), total=Sum('total', filter=Q(status='received')),
    )
    return {'id': supplier.pk, 'name': supplier.name, 'contactPerson': supplier.contact_person, 'phone': supplier.phone,
            'email': supplier.email, 'taxNumber': supplier.tax_number, 'address': supplier.address, 'notes': supplier.notes,
            'purchaseCount': purchases['count'], 'totalSpend': number(purchases['total'] or ZERO)}


def deduction_data(entry, correctable=False):
    return {'id': entry.pk, 'orderId': entry.order_id, 'orderItemId': entry.order_item_id, 'source': entry.order_source,
            'item': entry.item_name, 'status': entry.status, 'createdAt': entry.created_at, 'disposition': entry.disposition,
            'dispositionNote': entry.disposition_note, 'dispositionAt': entry.disposition_at,
            'menuItemId': entry.menu_item_id, 'details': entry.details,
            'correctable': correctable and not entry.disposition}


def can_correct(entry):
    from order.models import Order
    from order.service_models import ServiceTicket
    orders = ServiceTicket.objects if entry.order_source == 'staff' else Order.objects
    scoped = orders.filter(pk=entry.order_id, restaurant=entry.restaurant)
    if entry.order_source == 'qr':
        return scoped.filter(Q(status='cancelled') | Q(payments__status='refunded') & ~Q(payment_status='paid')).exists()
    return scoped.filter(Q(status='cancelled') | Q(paid_amount__lt=F('total'))).exists()


def expiry_rows(batches, config, manager, now):
    rows = [batch_data(batch, config, manager, now) for batch in batches]
    rows.sort(key=lambda item: (item['remainingDays'] is None, item['remainingDays'] or 0, item['purchaseDate'], str(item['id'])))
    seen = set()
    for row in rows:
        row['useFirst'] = row['status'] != 'Used up' and row['materialId'] not in seen
        if row['useFirst']:
            seen.add(row['materialId'])
    return rows


def stock_alerts(restaurant, policy, manager, materials, minimums, batches, reserved, unpaid):
    """Current problems, newest state only. Nothing is raised before tracking starts."""
    if policy.tracking_status != Tracking.ACTIVE:
        return []
    wanted, alerts = set({**DEFAULTS, **policy.config}['alertTypes']) | {'negative_stock'}, []

    def add(kind, key, title, message, suggestion, material=None, active=True, **extra):
        since = set_alert_state(restaurant, key, kind if active else 'normal')
        if active and kind in wanted:
            alerts.append({'id': f'{kind}:{key}', 'type': kind, 'title': title, 'message': message, 'suggestion': suggestion,
                           'materialId': material.pk if material else None, 'since': since, **extra})

    counts = latest_counts(materials)
    for material in materials:
        held = reserved.get(material.pk, ZERO)
        amounts = {'unit': material.unit, 'currentQuantity': number(material.stock_quantity),
                   'minimumQuantity': number(minimums[material.pk]), 'reservedQuantity': number(held)}
        state = material_state(material.stock_quantity - held, minimums[material.pk])
        negative = material.stock_quantity < 0
        add('negative_stock', f'negative:{material.pk}', 'Negative stock', material.name,
            'Check for a missing delivery, a wrong recipe amount or a skipped count.', material, negative, **amounts)
        add(state if state != 'normal' else 'low_stock', f'material:{material.pk}',
            'Out of stock' if state == 'out_of_stock' else 'Low stock', material.name,
            'Open orders need this stock. Review it and reorder.' if held else 'Review stock and reorder.',
            material, state != 'normal' and not negative, **amounts)
        count = counts.get(material.pk)
        add('high_variance', f'variance:{material.pk}', 'High variance', material.name,
            'Counted stock differs from expected stock. Look for unrecorded waste or a wrong recipe amount.',
            material, bool(count and count.high), unit=material.unit,
            variance=number(count.variance) if count else None, variancePercent=number(count.variance_percent) if count else None)
        add('count_due', f'count:{material.pk}', 'Count due', material.name,
            'Count this material today.' if material.count_frequency == 'daily' else 'This material is due its weekly count.',
            material, count_due(material, restaurant), unit=material.unit)
    by_id = {material.pk: material for material in materials}
    for row in batches:
        state = row['status']
        kind = 'expired' if state == 'Expired' else 'expiring'
        add(kind, f"batch:{row['id']}", state, row['material'],
            'Review this batch before use.' if state == 'Expired' else 'Use this batch first.', by_id[row['materialId']],
            state in ('Expired', 'Use soon', 'Watch'), batchNumber=row['batchNumber'])
    if manager:
        for dish in missing_recipes(restaurant, policy):
            add('needs_recipe', f"recipe:{dish['menuItemId']}", 'Needs recipe', dish['item'],
                'It was sold but stock was not reduced. Add its recipe or mark it as not tracked.', menuItemId=dish['menuItemId'])
        waiting = [row for row in unpaid if not row[2]]
        add('unpaid_orders', 'unpaid', 'Unpaid orders', f'{len(waiting)} unpaid orders need a decision',
            'Choose whether each order was served or never cooked.', active=bool(waiting))
    priority = ['negative_stock', 'out_of_stock', 'low_stock', 'expired', 'unpaid_orders', 'needs_recipe', 'high_variance',
                'expiring', 'count_due']
    return sorted(alerts, key=lambda alert: priority.index(alert['type']))


def restaurant_alerts(restaurant, policy):
    """Everything a manager would see in Stock alerts right now."""
    config = {**DEFAULTS, **policy.config}
    materials = list(material_rows(restaurant).order_by('category__name', 'name'))
    unpaid = unpaid_orders(restaurant, policy)
    batches = InventoryBatch.objects.filter(material__in=materials, quantity_remaining__gt=0).select_related('material')
    return stock_alerts(restaurant, policy, True, materials, minimums_for(restaurant, config, materials),
                        expiry_rows(batches, config, True, timezone.now()), reserved_stock(restaurant, policy, unpaid), unpaid)


class InventoryView(APIView):
    permission_classes = [IsAuthenticated]
    resource = ''

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        role = request.user.role
        if role not in OPERATORS or not request.user.is_active:
            raise PermissionDenied('This role cannot access inventory.')
        restaurants = Restaurant.objects.filter(status='active')
        if role == 'owner':
            restaurants = restaurants.filter(owner=request.user)
        else:
            restaurants = restaurants.filter(pk__in=ChefStaff.objects.filter(
                user=request.user, action__in=WORKING_STAFF_ACTIONS,
            ).values('restaurant_id'))
        selected = request.query_params.get('restaurantId')
        if selected is not None:
            restaurants = restaurants.filter(pk=serializers.IntegerField(min_value=1).run_validation(selected))
        portal = request.query_params.get('portal')
        if portal == 'ts':
            restaurants = restaurants.exclude(ordering_mode=Restaurant.OrderingMode.QR)
        elif portal == 'qr':
            restaurants = restaurants.exclude(ordering_mode=Restaurant.OrderingMode.STAFF)
        if role == 'bartender':
            restaurants = restaurants.filter(has_bar=True)
        self.restaurant = restaurants.order_by('pk').first()
        if not self.restaurant:
            raise PermissionDenied('No active restaurant is available for this role.')
        self.manager = role in MANAGERS
        self.policy = sync_tracking(self.restaurant)
        self.config = {**DEFAULTS, **self.policy.config}
        self.tracking = self.policy.tracking_status == Tracking.ACTIVE
        # Bar and kitchen teams work with their own materials unless the manager opened everything up.
        self.station = None
        if not self.manager and self.config['ownCategoryOnly'] and self.restaurant.has_bar:
            self.station = InventoryMaterial.Station.BAR if role == 'bartender' else InventoryMaterial.Station.KITCHEN
        feature_request = self.resource == 'feature' or (self.resource == 'recipe-library' and kwargs.get('section') == 'feature')
        if not feature_request and not module_active(self.restaurant):
            raise PermissionDenied(NOT_IN_PLAN)
        if self.resource in MANAGER_ONLY or (self.resource in {'materials', 'recipe-library'} and request.method != 'GET'):
            self.require_manager()

    def require_manager(self):
        if not self.manager:
            raise PermissionDenied('Only a manager can perform this action.')

    def get_material(self, key, lock=False):
        queryset = self.materials()
        return find(queryset.select_for_update(of=('self',)) if lock else queryset, key)

    def materials(self, archived=False):
        rows = material_rows(self.restaurant, archived)
        return rows.filter(station=self.station) if self.station else rows

    def in_station(self, queryset, prefix='material__'):
        return queryset.filter(**{f'{prefix}station': self.station}) if self.station else queryset

    def get_supplier(self, key):
        return find(supplier_rows(self.restaurant), key) if key else None

    def purchases(self):
        rows = InventoryPurchase.objects.filter(restaurant=self.restaurant)
        if self.station:
            rows = rows.filter(pk__in=InventoryPurchaseLine.objects.filter(material__station=self.station).values('purchase_id'))
        return rows.select_related('supplier', 'created_by', 'received_by').prefetch_related('lines__material')

    def batches(self):
        queryset = InventoryBatch.objects.filter(material__restaurant=self.restaurant, material__archived_at__isnull=True,
                                                quantity_remaining__gt=0).select_related('material').order_by('expiry_date', 'purchase_date', 'pk')
        return self.in_station(queryset)

    def movements(self):
        return self.in_station(InventoryMovement.objects.filter(material__restaurant=self.restaurant)).select_related(
            'material__category', 'batch__purchase_line', 'actor', 'deduction',
        )

    def get(self, request, record_id=None):
        if self.resource == 'feature':
            active = module_active(self.restaurant)
            return Response({'restaurantId': self.restaurant.pk, 'entitled': entitled(self.restaurant), 'enabled': active,
                             'currency': self.restaurant.currency,
                             'tracking': tracking_data(self.restaurant, self.policy) if active else None},
                            headers={'Cache-Control': 'no-store'})
        if self.resource == 'image-generation':
            return Response({'enabled': image_ready()}, headers={'Cache-Control': 'no-store'})
        if self.resource == 'settings':
            return Response(self.settings_data())
        if self.resource == 'setup':
            return Response({**tracking_data(self.restaurant, self.policy, with_readiness=True),
                             'readiness': readiness(self.restaurant, self.policy)})
        if self.resource == 'untracked-items':
            return Response(self.item_links())
        if self.resource == 'unpaid-orders':
            return Response([unpaid_data(row) for row in unpaid_orders(self.restaurant, self.policy)])
        if self.resource == 'dish-use':
            return Response([row for row in self.item_links() if row['linked']])
        if self.resource == 'prep':
            return Response(self.prep_recipes())
        if self.resource == 'suppliers':
            return Response([supplier_data(item) for item in supplier_rows(self.restaurant)])
        if self.resource == 'purchases':
            queryset = self.purchases()
            if record_id:
                return Response(purchase_data(find(queryset, record_id), self.manager, detail=True))
            limit = serializers.IntegerField(min_value=1, max_value=300).run_validation(request.query_params.get('limit', 300))
            offset = serializers.IntegerField(min_value=0).run_validation(request.query_params.get('offset', 0))
            return Response([purchase_data(item, self.manager) for item in queryset[offset:offset + limit]])
        if self.resource == 'recipes':
            return self.get_recipes()
        if self.resource == 'recipe-deductions':
            return self.get_deductions()
        if self.resource == 'dispositions':
            entries = self.refundable()[:300]
            return Response([deduction_data(entry, correctable=True) for entry in entries if entry.disposition or can_correct(entry)])
        if self.resource == 'reports':
            return self.get_report()
        now = timezone.now()
        if self.resource in {'expiry', 'batches'}:
            return Response(expiry_rows(self.batches(), self.config, self.manager, now))
        if self.resource == 'materials' and record_id:
            material = self.get_material(record_id)
            batches = InventoryBatch.objects.filter(material=material).select_related('material')
            history = self.movements().filter(material=material)[:100]
            minimum = minimums_for(self.restaurant, self.config, [material])[material.pk]
            held = reserved_stock(self.restaurant, self.policy).get(material.pk, ZERO)
            return Response({**self.full_material(material, minimum, held), 'counts': [count_data(row) for row in material.counts.select_related(
                                 'material', 'actor')[:20]], 'batches': expiry_rows(batches, self.config, self.manager, now),
                             'movements': [movement_data(entry, self.manager) for entry in history]})
        archived = request.query_params.get('archived') == 'true' and self.manager and self.resource == 'materials'
        if self.resource == 'overview' and self.manager and self.tracking:
            reconcile_if_due(self.restaurant)
        materials = self.materials(archived).order_by('category__name', 'name')
        if self.resource == 'materials':
            search = request.query_params.get('search', '').strip()
            category = request.query_params.get('categoryId')
            if search:
                materials = materials.filter(Q(name__icontains=search) | Q(category__name__icontains=search))
            if category:
                materials = materials.filter(category_id=serializers.UUIDField().run_validation(category))
        materials = list(materials)
        minimums = minimums_for(self.restaurant, self.config, materials)
        unpaid = unpaid_orders(self.restaurant, self.policy)
        reserved = reserved_stock(self.restaurant, self.policy, unpaid)
        counts = latest_counts(materials)
        rows = [self.full_material(item, minimums[item.pk], reserved.get(item.pk, ZERO), counts.get(item.pk)) for item in materials]
        if self.resource == 'materials':
            return Response(rows)
        batches = list(self.batches())
        batch_rows = expiry_rows(batches, self.config, self.manager, now)
        alerts = stock_alerts(self.restaurant, self.policy, self.manager, materials, minimums, batch_rows, reserved, unpaid)
        # No scheduler is needed while someone uses the app. The stations and the bell ask for alerts all day.
        send_digest_if_due(self.restaurant, self.policy)
        if self.resource == 'alerts':
            return Response(alerts, headers={'Cache-Control': 'no-store'})
        if self.resource != 'overview':
            raise NotFound()
        summary = {'materials': len(rows), 'negativeStock': sum(row['status'] == 'negative_stock' for row in rows), 'lowStock': sum(row['status'] == 'low_stock' for row in rows),
                   'outOfStock': sum(row['status'] == 'out_of_stock' for row in rows),
                   'expiring': sum(row['status'] == 'Use soon' for row in batch_rows), 'expired': sum(row['status'] == 'Expired' for row in batch_rows)}
        if self.manager:
            summary.update(inventoryValue=number(sum((item.quantity_remaining * (item.unit_cost or ZERO) for item in batches), ZERO).quantize(CENT)),
                           valueAtRisk=number(sum((Decimal(row['valueAtRisk']) for row in batch_rows), ZERO)))
        payload = {'restaurant': self.restaurant.resturent_name, 'categories': [category_data(item) for item in
                   InventoryCategory.objects.filter(restaurant=self.restaurant)], 'materials': rows, 'batches': batch_rows,
                   'summary': summary, 'alerts': alerts, 'tracking': tracking_data(self.restaurant, self.policy, with_readiness=self.manager),
                   'accuracy': accuracy_data(self.restaurant, materials) if self.tracking else None,
                   'recentPurchases': [purchase_data(item, self.manager) for item in self.purchases()[:5]]}
        if self.manager:
            payload['currency'] = self.restaurant.currency
            payload['needsRecipe'] = missing_recipes(self.restaurant, self.policy) if self.tracking else []
            payload['unpaidOrders'] = [unpaid_data(row) for row in unpaid if not row[2]]
            payload['today'] = stock_summary(self.restaurant, day_start(self.restaurant, self.restaurant.service_date())) if self.tracking else None
        return Response(payload, headers={'Cache-Control': 'no-store'})

    def full_material(self, material, minimum, reserved, count=None):
        data = material_data(material, minimum, reserved)
        count = count or latest_counts([material]).get(material.pk)
        data['accuracy'] = accuracy_status(material, count, self.restaurant) if self.tracking else None
        data['countDue'] = count_due(material, self.restaurant)
        if self.manager:
            data['unitCost'] = number(material.unit_cost)
        return data

    def refundable(self):
        return InventoryDeduction.objects.filter(
            restaurant=self.restaurant, status='deducted', order_source__in=['staff', 'qr'],
        ).exclude(movement_type=Type.WRITE_OFF)

    def item_links(self):
        from .inventory_stock import active_recipe_items
        ready = active_recipe_items(self.restaurant)
        untracked = set(InventoryUntrackedItem.objects.filter(item__restaurant=self.restaurant).values_list('item_id', flat=True))
        return [{'id': item.pk, 'name': item.item_name, 'category': item.category.Category_name, 'linked': item.pk in ready,
                 'tracked': item.pk not in untracked, 'requiresMeasure': item.is_alcoholic and item.station_id == Item.Station.BAR}
                for item in Item.objects.filter(restaurant=self.restaurant).select_related('category').order_by('item_name')]

    def prep_recipes(self):
        rows = InventoryRecipe.objects.filter(restaurant=self.restaurant, active=True, output_material__isnull=False).select_related('output_material')
        return [{'id': row.pk, 'name': row.name, 'outputQuantity': number(row.output_quantity), 'unit': row.output_material.unit,
                 'material': row.output_material.name} for row in self.in_station(rows, 'output_material__')]

    def settings_data(self):
        country = self.restaurant.country.strip().upper() or self.restaurant.region
        tax_label = {'UAE': 'TRN', 'UNITED ARAB EMIRATES': 'TRN', 'UK': 'VAT number', 'GB': 'VAT number',
                     'IE': 'VAT number', 'IRELAND': 'VAT number', 'GH': 'TIN', 'GHANA': 'TIN'}.get(country, 'Tax registration number')
        return {**self.config, 'enabled': self.policy.enabled, 'currency': self.restaurant.currency, 'taxLabel': tax_label,
                'emailStatus': 'connected' if email_ready() else 'not_connected',
                'digestSentOn': self.policy.digest_sent_on,
                'categories': [category_data(item) for item in InventoryCategory.objects.filter(restaurant=self.restaurant)]}

    def get_recipes(self):
        items = Item.objects.filter(restaurant=self.restaurant).select_related('category').prefetch_related('inventory_recipe').order_by('item_name')
        selected = self.request.query_params.get('itemId')
        if selected:
            items = items.filter(pk=serializers.IntegerField(min_value=1).run_validation(selected))
        items = list(items)
        recipes = {}
        for recipe in InventoryRecipe.objects.filter(restaurant=self.restaurant, item_id__in=[item.pk for item in items]).order_by(
            'created_at', 'id',
        ).prefetch_related('ingredients'):
            recipes.setdefault(recipe.item_id, recipe)
        return Response([{'itemId': item.pk, 'name': item.item_name, 'category': item.category.Category_name,
                          'ingredients': [{'materialId': line.material_id, 'quantity': number(line.quantity), 'unit': line.unit}
                                          for line in (recipes[item.pk].ingredients.all() if item.pk in recipes else item.inventory_recipe.all())]}
                         for item in items])

    @transaction.atomic
    def post(self, request, record_id=None):
        resource = self.resource
        if resource == 'categories':
            return self.save_category()
        if resource == 'suppliers':
            return self.save_supplier()
        if resource == 'supplier-archive':
            supplier = find(supplier_rows(self.restaurant).select_for_update(), record_id)
            supplier.archived_at = timezone.now()
            supplier.save(update_fields=['archived_at'])
            return Response(status=204)
        if resource == 'materials':
            return self.save_material()
        if resource == 'material-archive':
            material = self.get_material(record_id, lock=True)
            if (InventoryRecipeLine.objects.filter(material=material).exists() or InventoryRecipeOption.objects.filter(material=material).exists()
                    or InventoryRecipe.objects.filter(output_material=material).exists()):
                raise InventoryConflict('Remove the material from its recipes before archiving it.')
            material.archived_at = timezone.now()
            material.save(update_fields=['archived_at'])
            return Response(status=204)
        if resource in {'add-stock', 'usage', 'count'}:
            return self.change_stock(record_id)
        if resource == 'start-tracking':
            confirm = serializers.BooleanField().run_validation(request.data.get('confirmIncomplete', False))
            self.policy = start_tracking(self.restaurant, request.user, confirm)
            return Response(tracking_data(self.restaurant, self.policy))
        if resource == 'untracked-items':
            return self.save_untracked()
        if resource == 'unpaid-orders':
            data = validate(UnpaidInput, request.data)
            resolve_unpaid(self.restaurant, data['source'], data['orderId'], data['choice'], request.user, data['note'])
            return Response({'saved': True})
        if resource == 'dish-use':
            return self.record_dish_use()
        if resource == 'prep':
            data = validate(PrepInput, request.data)
            recipe = find(self.in_station(InventoryRecipe.objects.filter(
                restaurant=self.restaurant, active=True, output_material__isnull=False), 'output_material__'), data['recipeId'])
            changed = prepare_batch(recipe, data['quantity'], request.user, data['note'])
            after_change(self.restaurant, changed)
            return Response({'saved': True}, status=201)
        if resource == 'purchases':
            return self.create_purchase()
        if resource == 'receive':
            purchase = find(self.purchases().select_for_update(of=('self',)), record_id)
            self.receive_purchase(purchase)
            return Response(purchase_data(purchase, self.manager, detail=True))
        if resource == 'dispositions':
            lock_stock(self.restaurant)
            data = validate(DispositionInput, request.data)
            records = self.refundable().select_for_update().filter(order_item_id=record_id)
            if data.get('source'):
                records = records.filter(order_source=data['source'])
            found = list(records[:2])
            if len(found) > 1:
                raise ValidationError('Choose the source of this served item.')
            if not found:
                raise NotFound('This served item is unavailable.')
            entry = found[0]
            if not can_correct(entry):
                raise InventoryConflict('Stock can be corrected after the served order is cancelled or refunded.')
            after_change(self.restaurant, correct_deduction(entry, data['disposition'], data['note'], request.user))
            return Response(deduction_data(entry))
        raise NotFound()

    def record_dish_use(self):
        data = validate(DishInput, self.request.data)
        if not self.tracking:
            raise InventoryConflict('Start stock tracking before recording dishes.')
        if data['kind'] == 'comp':
            self.require_manager()
        item = find(Item.objects.filter(restaurant=self.restaurant), data['itemId'])
        entry = record_dish(self.restaurant, item, data['quantity'], data['kind'], self.request.user, request_id=data['requestId'],
                            chosen=data['selectedOptions'], reason=data['reason'], note=data['note'])
        after_change(self.restaurant, list(InventoryMaterial.objects.filter(movements__deduction=entry).distinct()))
        return Response(deduction_data(entry), status=201)

    def save_untracked(self):
        data = validate(UntrackedInput, self.request.data)
        items = Item.objects.filter(restaurant=self.restaurant, pk__in=data['itemIds'])
        if data['tracked']:
            InventoryUntrackedItem.objects.filter(item__in=items).delete()
        else:
            InventoryUntrackedItem.objects.bulk_create(
                [InventoryUntrackedItem(item=item, actor=self.request.user) for item in items], ignore_conflicts=True)
        return Response({'saved': True})

    @transaction.atomic
    def patch(self, request, record_id=None):
        if self.resource == 'categories':
            return self.save_category(record_id)
        if self.resource == 'materials':
            return self.save_material(record_id)
        if self.resource == 'suppliers':
            return self.save_supplier(record_id)
        raise NotFound()

    @transaction.atomic
    def put(self, request, record_id=None):
        if self.resource == 'settings':
            Restaurant.objects.select_for_update().get(pk=self.restaurant.pk)
            from .inventory_models import InventorySettings
            policy, _ = InventorySettings.objects.get_or_create(restaurant=self.restaurant)
            incoming = request.data.get('settings', request.data)
            data = validate(SettingsInput, incoming)
            config = {**DEFAULTS, **policy.config, **data}
            if config['expiryWatchDays'] <= config['expirySoonDays']:
                raise ValidationError('The watch window must be longer than the use soon window.')
            policy.config = config
            policy.save(update_fields=['config', 'updated_at'])
            self.policy, self.config = policy, config
            if 'costMethod' in data:
                for material in material_rows(self.restaurant).select_for_update(of=('self',)).order_by('pk'):
                    refresh_cost(material, data['costMethod'])
                    material.save(update_fields=['unit_cost'])
            return Response(self.settings_data())
        if self.resource == 'recipes':
            return self.save_recipe()
        if self.resource == 'prices':
            return self.save_prices(record_id)
        raise NotFound()

    def save_category(self, key=None):
        data = validate(CategoryInput, self.request.data)
        Restaurant.objects.select_for_update().get(pk=self.restaurant.pk)
        categories = InventoryCategory.objects.filter(restaurant=self.restaurant)
        if categories.filter(name__iexact=data['name']).exclude(pk=key).exists():
            raise InventoryConflict('A category with this name already exists.')
        category = find(categories, key) if key else InventoryCategory(restaurant=self.restaurant)
        category.name = data['name']
        category.save()
        return Response(category_data(category), status=200 if key else 201)

    def save_supplier(self, key=None):
        data = validate(SupplierInput, self.request.data, partial=bool(key))
        record = find(supplier_rows(self.restaurant).select_for_update(), key) if key else InventorySupplier(restaurant=self.restaurant)
        for field, value in data.items():
            setattr(record, {'contactPerson': 'contact_person', 'taxNumber': 'tax_number'}.get(field, field), value)
        record.save()
        return Response(supplier_data(record), status=200 if key else 201)

    def save_material(self, key=None):
        data = validate(MaterialInput if key else OpeningInput, self.request.data, partial=bool(key))
        lock_stock(self.restaurant)
        material = self.get_material(key, lock=True) if key else InventoryMaterial(restaurant=self.restaurant)
        if key and data.get('unit', material.unit) != material.unit and (
            material.stock_quantity or InventoryRecipeLine.objects.filter(material=material).exists() or
            InventoryRecipeOption.objects.filter(material=material).exists() or material.movements.exists()
        ):
            raise InventoryConflict('The unit cannot change once a material has stock history or a recipe. Archive it and add a new one.')
        if 'categoryId' in data:
            material.category = find(InventoryCategory.objects.filter(restaurant=self.restaurant), data['categoryId'])
        if 'preferredSupplierId' in data:
            material.preferred_supplier = self.get_supplier(data['preferredSupplierId'])
        fields = {'name': 'name', 'unit': 'unit', 'image': 'image', 'minimumQuantity': 'minimum_quantity', 'shelfLifeDays': 'shelf_life_days',
                  'station': 'station', 'yieldPercent': 'yield_percent', 'countFrequency': 'count_frequency'}
        for field, target in fields.items():
            if field in data:
                setattr(material, target, data[field])
        material.save()
        opening = data.get('initialQuantity')
        if not key and data.get('initialUnitCost') is not None:
            material.unit_cost = data['initialUnitCost']
            material.save(update_fields=['unit_cost'])
        if opening is not None and not key:
            actor, now = self.request.user, timezone.now()
            if opening:
                receive(material, opening, actor, now, kind=Type.OPENING, reason='Opening count', supplier=material.preferred_supplier,
                        unit_cost=data.get('initialUnitCost'), expiry_date=data.get('initialExpiryDate'))
            # The batch above keeps the cost and expiry. This records that the material was counted.
            count = InventoryCount.objects.create(
                material=material, kind=InventoryCount.Kind.OPENING, expected=opening, counted=opening, variance=ZERO,
                variance_percent=ZERO, actor=actor)
            material.last_counted_at = count.created_at
            material.save(update_fields=['last_counted_at'])
        return Response(self.full_material(material, material.minimum_quantity, ZERO), status=200 if key else 201)

    def change_stock(self, key):
        data = validate({'add-stock': DeliveryInput, 'usage': UsageInput, 'count': CountInput}[self.resource], self.request.data)
        lock_stock(self.restaurant)
        material = self.get_material(key or data['materialId'], lock=True)
        actor = self.request.user
        if not self.manager and any(field in data for field in ('unitCost', 'recordedAt', 'purchaseDate')):
            raise PermissionDenied('Only a manager can set costs or backdate a stock movement.')
        stamp = data.get('recordedAt', timezone.now())
        reason, note = data['reason'], data['note']
        if self.resource == 'add-stock':
            receive(material, data['quantity'], actor, stamp, reason=reason, note=note, unit_cost=data.get('unitCost'),
                    purchase_date=data.get('purchaseDate'), expiry_date=data.get('expiryDate'), supplier=self.get_supplier(data.get('supplierId')))
            after_change(self.restaurant, [material])
            return Response(self.full_material(material, material.minimum_quantity, ZERO), status=201)
        if self.resource == 'count':
            material, count = record_count(self.restaurant, material.pk, data['countedQuantity'], actor, stamp, reason, note)
            return Response({**count_data(count), 'before': number(count.expected), 'after': number(material.stock_quantity),
                             'difference': number(count.variance),
                             'alert': 'High variance. Check waste, deliveries and recipe amounts.' if count.high else None})
        exceeded = consume(material, data['quantity'], USAGE_TYPES[reason], reason, actor, stamp, note)
        after_change(self.restaurant, [material])
        return Response({'material': material_data(material), 'alert': 'Usage exceeded recorded stock' if exceeded else None})

    @staticmethod
    def purchase_total(purchase, lines):
        purchase.prices_missing = any(line.unit_price is None for line in lines)
        subtotal = sum((line.quantity * (line.unit_price or ZERO) for line in lines), ZERO)
        purchase.total = ZERO if purchase.prices_missing else max(ZERO, subtotal + purchase.tax - purchase.discount).quantize(CENT)

    def create_purchase(self):
        data = validate(PurchaseInput, self.request.data)
        lines = data['lines']
        if not self.manager and (data['status'] == 'draft' or data.get('supplierId') or data.get('purchaseDate') or
                                 data['taxAmount'] or data['discountAmount'] or any('unitPrice' in item for item in lines)):
            raise PermissionDenied('Chefs can receive purchases without supplier or cost fields.')
        material_ids = {line['materialId'] for line in lines}
        material_by_id = self.materials().filter(pk__in=material_ids).in_bulk()
        if len(material_ids) != len(material_by_id):
            raise ValidationError('Select active materials from this restaurant.')
        purchase = InventoryPurchase.objects.create(
            restaurant=self.restaurant, supplier=self.get_supplier(data.get('supplierId')), purchase_date=data.get('purchaseDate', timezone.now()),
            tax=data['taxAmount'], discount=data['discountAmount'], note=data['note'], created_by=self.request.user,
        )
        saved = InventoryPurchaseLine.objects.bulk_create([
            InventoryPurchaseLine(purchase=purchase, material=material_by_id[line['materialId']], quantity=line['quantity'],
                                  unit_price=line.get('unitPrice'), expiry_date=line.get('expiryDate')) for line in lines
        ])
        self.purchase_total(purchase, saved)
        purchase.save(update_fields=['total', 'prices_missing'])
        if data['status'] == 'received':
            self.receive_purchase(purchase)
        return Response(purchase_data(find(self.purchases(), purchase.pk), self.manager, detail=True), status=201)

    def receive_purchase(self, purchase):
        if purchase.status != 'draft':
            raise InventoryConflict('This purchase has already been received.')
        lines = list(purchase.lines.all())
        if not lines:
            raise ValidationError('Add a material line before receiving this purchase.')
        lock_stock(self.restaurant)
        ids = {line.material_id for line in lines}
        records = material_rows(self.restaurant).filter(pk__in=ids).select_for_update(of=('self',)).order_by('pk')
        materials = {material.pk: material for material in records}
        if len(materials) != len(ids):
            raise InventoryConflict('A material in this draft has been archived.')
        stamp = timezone.now()
        purchase_date = timezone.localtime(purchase.purchase_date, zone_for(self.restaurant)).date()
        for line in lines:
            receive(materials[line.material_id], line.quantity, self.request.user, stamp, note=purchase.note, unit_cost=line.unit_price, purchase_line=line,
                    supplier=purchase.supplier, purchase_date=purchase_date, expiry_date=line.expiry_date)
        purchase.status, purchase.received_by, purchase.received_at = 'received', self.request.user, stamp
        purchase.save(update_fields=['status', 'received_by', 'received_at'])
        after_change(self.restaurant, list(materials.values()))

    def save_prices(self, key):
        purchase = find(self.purchases().select_for_update(of=('self',)), key)
        if purchase.status != 'received':
            raise InventoryConflict('Receive the purchase before correcting prices.')
        data = validate(PricesInput, self.request.data)
        lines = {row.pk: row for row in purchase.lines.all()}
        if any(item['id'] not in lines for item in data['lines']):
            raise ValidationError('Select lines from this purchase.')
        lock_stock(self.restaurant)
        material_ids = {line.material_id for line in lines.values()}
        materials = list(InventoryMaterial.objects.select_for_update(of=('self',)).select_related('restaurant').filter(
            pk__in=material_ids).order_by('pk'))
        for item in data['lines']:
            line = lines[item['id']]
            line.unit_price = price = item['unitPrice']
            line.save(update_fields=['unit_price'])
            InventoryBatch.objects.filter(purchase_line=line).update(unit_cost=price)
            for row in InventoryMovement.objects.filter(batch__purchase_line=line):
                row.unit_cost = price
                row.total_cost = (abs(row.quantity_change or row.disposition_quantity or ZERO) * price).quantize(CENT) if price is not None else None
                row.save(update_fields=['unit_cost', 'total_cost'])
        for material in materials:
            refresh_cost(material)
            material.save(update_fields=['unit_cost'])
        purchase.tax = data.get('taxAmount', purchase.tax)
        purchase.discount = data.get('discountAmount', purchase.discount)
        self.purchase_total(purchase, lines.values())
        purchase.save(update_fields=['tax', 'discount', 'total', 'prices_missing'])
        return Response(purchase_data(purchase, True, detail=True))

    def save_recipe(self):
        data = validate(RecipeInput, self.request.data)
        item = find(Item.objects.filter(restaurant=self.restaurant).select_for_update(), data['itemId'])
        recipe = InventoryRecipe.objects.select_for_update().filter(restaurant=self.restaurant, item=item).order_by('created_at', 'id').first()
        ids = {entry['materialId'] for entry in data['ingredients']}
        materials = {entry.pk: entry for entry in material_rows(self.restaurant).filter(pk__in=ids).select_for_update(of=('self',)).order_by('pk')}
        if set(materials) != ids:
            raise ValidationError('Select active materials from this restaurant.')
        lines = []
        for row in data['ingredients']:
            material = materials[row['materialId']]
            try:
                if converted(row['quantity'], row['unit'], material.unit) <= ZERO:
                    raise ValueError('Enter a positive quantity in the material unit.')
            except ValueError as failure:
                raise ValidationError(str(failure)) from failure
            lines.append(InventoryRecipeLine(item=None if recipe else item, recipe=recipe, material=material,
                                             name=material.name, quantity=row['quantity'], unit=row['unit']))
        (recipe.ingredients if recipe else item.inventory_recipe).all().delete()
        InventoryRecipeLine.objects.bulk_create(lines)
        if recipe:
            from .recipe_api import audit_recipe
            audit_recipe(recipe, self.request.user, 'updated')
        return Response({'itemId': item.pk, 'ingredients': data['ingredients']})

    def get_deductions(self):
        source = self.request.query_params.get('source')
        order_id = self.request.query_params.get('orderId')
        summaries = InventoryOrderDeduction.objects.filter(restaurant=self.restaurant)
        items = InventoryDeduction.objects.filter(restaurant=self.restaurant)
        if source:
            source = serializers.ChoiceField(choices=['staff', 'qr']).run_validation(source)
            summaries, items = summaries.filter(order_source=source), items.filter(order_source=source)
        if order_id:
            order_id = text(36).run_validation(order_id)
            summaries, items = summaries.filter(order_id=order_id), items.filter(order_id=order_id)
        limit = serializers.IntegerField(min_value=1, max_value=100).run_validation(self.request.query_params.get('limit', 30))
        grouped = {}
        keys = list(summaries[:limit])
        if keys:
            for entry in items.filter(order_id__in={row.order_id for row in keys}):
                grouped.setdefault((entry.order_source, entry.order_id), []).append(deduction_data(entry))
        return Response([{'orderId': row.order_id, 'source': row.order_source, 'status': row.status,
                          'tableId': row.table_id, 'tableName': row.table_name, 'tableNumber': row.table_number,
                          'deductedItems': row.deducted_items, 'unresolvedItems': row.unresolved_items,
                          'exceeded': row.exceeded, 'createdAt': row.created_at,
                          'items': grouped.get((row.order_source, row.order_id), [])} for row in keys])

    def get_report(self):
        parameters = self.request.query_params.copy()
        for source, target in (('from', 'fromDate'), ('to', 'toDate')):
            if source in parameters and target not in parameters:
                parameters[target] = parameters[source]
        query = validate(ReportInput, parameters)
        kind = query['type']
        if kind != 'history':
            self.require_manager()
        selected = query.get('materialId')
        category = query.get('categoryId')
        supplier = query.get('supplierId')
        start, end = query.get('fromDate'), query.get('toDate')
        if start and end and start > end:
            raise ValidationError('The start date must be before the end date.')
        # Report days follow the restaurant's own time zone.
        since = day_start(self.restaurant, start) if start else None
        until = day_start(self.restaurant, end + timedelta(days=1)) if end else None

        def between(queryset, field):
            if since:
                queryset = queryset.filter(**{f'{field}__gte': since})
            return queryset.filter(**{f'{field}__lt': until}) if until else queryset

        if kind == 'dishes':
            return Response(self.dish_report(between(InventoryDeduction.objects.filter(
                restaurant=self.restaurant, order_source__in=['staff', 'qr']), 'created_at')))
        if kind in {'counts', 'variance'}:
            counts = between(InventoryCount.objects.filter(material__restaurant=self.restaurant), 'created_at')
            if selected:
                counts = counts.filter(material_id=selected)
            if category:
                counts = counts.filter(material__category_id=category)
            if kind == 'counts':
                return Response([count_data(row) for row in counts.select_related('material', 'actor')[:5000]])
            return Response(self.variance_report(counts, between(self.movements(), 'recorded_at')))
        if kind in {'purchases', 'supplier-purchases'}:
            rows = self.purchases()
            if supplier:
                rows = rows.filter(supplier_id=supplier)
            return Response([purchase_data(purchase, True) for purchase in between(rows, 'purchase_date')[:5000]])
        if kind in {'stock', 'valuation', 'low-stock', 'expiry'}:
            batches = self.batches()
            materials = material_rows(self.restaurant)
            if selected:
                materials = materials.filter(pk=selected)
                batches = batches.filter(material_id=selected)
            if category:
                materials = materials.filter(category_id=category)
                batches = batches.filter(material__category_id=category)
            if kind == 'expiry':
                batches = batches.filter(expiry_date__isnull=False)
                if start:
                    batches = batches.filter(expiry_date__gte=start)
                if end:
                    batches = batches.filter(expiry_date__lte=end)
                return Response(expiry_rows(batches[:5000], self.config, True, timezone.now()))
            materials = list(materials.order_by('category__name', 'name'))
            minimums = minimums_for(self.restaurant, self.config, materials)
            values, expiring = defaultdict(Decimal), defaultdict(Decimal)
            soon = self.restaurant.service_date() + timedelta(days=7)
            for batch in batches:
                values[batch.material_id] += batch.quantity_remaining * (batch.unit_cost or ZERO)
                if batch.expiry_date and batch.expiry_date <= soon:
                    expiring[batch.material_id] += batch.quantity_remaining
            usage = daily_usage(self.restaurant)
            return Response([{'material': material.name, 'category': material.category.name, 'unit': material.unit,
                              'stockQuantity': number(material.stock_quantity), 'minimumQuantity': number(minimums[material.pk]),
                              'value': number(values[material.pk].quantize(CENT)), 'expiring': number(expiring[material.pk]),
                              'averageDailyUsage': number(round(usage.get(material.pk, ZERO), 4)),
                              'suggestedReorderQuantity': number(round(max(ZERO, usage.get(material.pk, ZERO) * 7 - material.stock_quantity), 4)),
                              'status': material_state(material.stock_quantity, minimums[material.pk])}
                             for material in materials if kind != 'low-stock' or
                             material_state(material.stock_quantity, minimums[material.pk]) != 'normal'])
        entries = self.movements()
        if kind == 'usage':
            entries = entries.filter(movement_type=Type.USE, quantity_change__lt=0)
        elif kind in {'waste', 'expenses'}:
            entries = entries.filter(movement_type__in=[Type.WASTE, Type.COMP, Type.WRITE_OFF, Type.REFIRE])
        if selected:
            entries = entries.filter(material_id=selected)
        if category:
            entries = entries.filter(material__category_id=category)
        if supplier:
            entries = entries.filter(batch__supplier_id=supplier)
        if query.get('staff'):
            staff = query['staff']
            entries = entries.filter(Q(actor__username__icontains=staff) | Q(actor__first_name__icontains=staff) | Q(actor__last_name__icontains=staff))
        return Response([movement_data(entry, self.manager) for entry in between(entries, 'recorded_at')[:5000]])

    def dish_report(self, sold):
        """Cost of sales and margin per dish. Dishes without a recipe have no cost."""
        costs = dict(InventoryMovement.objects.filter(deduction__in=sold, quantity_change__lt=0).values_list(
            'deduction_id').annotate(Sum('total_cost')))
        dishes = {}
        for entry in sold:
            row = dishes.setdefault(entry.item_name, {'sold': 0, 'revenue': ZERO, 'cost': ZERO, 'noRecipe': 0})
            row['sold'] += entry.quantity
            row['revenue'] += entry.revenue
            row['cost'] += costs.get(entry.pk) or ZERO
            row['noRecipe'] += entry.quantity if entry.status == 'needs_recipe' else 0
        return [{'dish': name, 'sold': row['sold'], 'revenue': number(row['revenue']),
                 'costOfSales': number(row['cost']) if not row['noRecipe'] else None,
                 'marginPercent': number(((row['revenue'] - row['cost']) * 100 / row['revenue']).quantize(Decimal('0.1')))
                 if row['revenue'] and not row['noRecipe'] else None, 'soldWithoutRecipe': row['noRecipe']}
                for name, row in sorted(dishes.items(), key=lambda pair: -pair[1]['sold'])]

    def variance_report(self, counts, moves):
        """Expected use against counted stock, worst first, so a repeated leak stands out."""
        used = defaultdict(lambda: defaultdict(Decimal))
        for row in moves.order_by().values('material_id', 'movement_type').annotate(total=Sum('quantity_change')):
            used[row['material_id']][row['movement_type']] += row['total']
        found = {}
        for count in counts.filter(kind='regular').select_related('material').order_by('created_at', 'pk'):
            row = found.setdefault(count.material_id, {'material': count.material, 'counts': 0, 'high': 0, 'total': ZERO})
            row.update(counts=row['counts'] + 1, high=row['high'] + count.high, total=row['total'] + count.variance, last=count)
        return [{'material': row['material'].name, 'unit': row['material'].unit, 'counts': row['counts'], 'highVariances': row['high'],
                 'totalVariance': number(row['total']), 'lastVariancePercent': number(row['last'].variance_percent),
                 'varianceCost': number((row['total'] * row['material'].unit_cost).quantize(CENT)) if row['material'].unit_cost is not None else None,
                 'sold': number(-used[key][Type.SALE]), 'waste': number(-used[key][Type.WASTE]),
                 'otherUse': number(-sum((used[key][kind] for kind in (Type.USE, Type.COMP, Type.REFIRE, Type.WRITE_OFF)), ZERO))}
                for key, row in sorted(found.items(), key=lambda pair: (-pair[1]['high'], pair[1]['total']))]


class PhotoThrottle(UserRateThrottle):
    """Every photo costs money at the provider."""
    scope = 'inventory-photo'
    rate = '40/day'


class PhotoInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['recipe', 'material'], default='material')
    name = text(120)
    detail = text(300, required=False, default='', allow_blank=True)


class PhotoView(InventoryView):
    """Separate from the other actions so a slow photo never holds a database transaction open."""
    resource = 'image-generation'
    http_method_names = ['get', 'post', 'options']

    def get_throttles(self):
        return [PhotoThrottle()] if self.request.method == 'POST' and image_ready() else []

    def post(self, request, record_id=None):
        data = validate(PhotoInput, request.data)
        return Response({'image': generate_photo(data['kind'], data['name'], data['detail'])}, status=201)
