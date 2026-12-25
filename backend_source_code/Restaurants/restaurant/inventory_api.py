from datetime import datetime, time, timedelta, timezone as utc
from decimal import Decimal
from math import ceil
from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ChefStaff
from item.models import Item
from .models import Restaurant
from .inventory_models import (
    InventoryBatch, InventoryCategory, InventoryDeduction, InventoryMaterial, InventoryMovement,
    InventoryOrderDeduction, InventoryPurchase, InventoryPurchaseLine, InventoryRecipe, InventoryRecipeLine, InventorySupplier,
)
from .inventory_stock import (
    DEFAULTS, USAGE_REASONS, WASTE_REASONS, CENT, ZERO, InventoryConflict, code, config_for, consume,
    converted, correct_deduction, daily_usage, entitled, material_state, minimums_for, receive, set_alert_state, settings_for,
)


MANAGERS = {'owner', 'manager'}
OPERATORS = MANAGERS | {'chef'}
REPORT_TYPES = {'stock', 'low-stock', 'valuation', 'history', 'purchases', 'supplier-purchases', 'usage', 'waste', 'expenses', 'expiry'}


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
    preferredSupplierId = serializers.UUIDField(required=False, allow_null=True)

    def validate_image(self, value):
        if value and not value.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,', '/media/')):
            raise ValidationError('Choose a PNG, JPEG, or WebP image.')
        return value


class OpeningInput(MaterialInput):
    initialQuantity = quantity(required=False)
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
    reason = serializers.ChoiceField(choices=USAGE_REASONS)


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
    enabled = serializers.BooleanField(required=False)
    recipesEnabled = serializers.BooleanField(required=False)
    expirySoonDays = serializers.IntegerField(min_value=1, max_value=30, required=False)
    expiryWatchDays = serializers.IntegerField(min_value=8, max_value=90, required=False)
    lowStockMode = serializers.ChoiceField(choices=['minimum', 'average_usage'], required=False)
    digestTime = serializers.RegexField(r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$', required=False)
    alertTypes = serializers.ListField(child=serializers.ChoiceField(choices=[
        'out_of_stock', 'low_stock', 'expiring', 'expired', 'price_rise', 'usage_spike', 'waste_summary',
    ]), max_length=7, required=False)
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


def material_data(material, minimum=None):
    minimum = material.minimum_quantity if minimum is None else minimum
    return {'id': material.pk, 'name': material.name, 'unit': material.unit, 'image': material.image,
            'categoryId': material.category_id, 'category': material.category.name,
            'stockQuantity': number(material.stock_quantity), 'minimumQuantity': number(material.minimum_quantity),
            'effectiveMinimum': number(minimum), 'shelfLifeDays': material.shelf_life_days,
            'preferredSupplierId': material.preferred_supplier_id, 'status': material_state(material.stock_quantity, minimum)}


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
            'dispositionQuantity': number(entry.disposition_quantity)}
    if manager:
        data.update(unitCost=number(entry.unit_cost), totalCost=number(entry.total_cost))
    return data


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
        return scoped.filter(Q(status='cancelled') | Q(payments__status='refunded')).exists()
    return scoped.filter(status='cancelled').exists()


class InventoryView(APIView):
    permission_classes = [IsAuthenticated]
    resource = ''

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        role = request.user.role
        allowed = OPERATORS | {'bartender'} if self.resource == 'alerts' else OPERATORS
        if role not in allowed or not request.user.is_active:
            raise PermissionDenied('This role cannot access inventory.')
        restaurants = Restaurant.objects.filter(status='active')
        if role == 'owner':
            restaurants = restaurants.filter(owner=request.user)
        else:
            restaurants = restaurants.filter(pk__in=ChefStaff.objects.filter(
                user=request.user, action='active',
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
        self.policy = settings_for(self.restaurant)
        self.config = {**DEFAULTS, **self.policy.config}
        feature_request = self.resource == 'feature' or (self.resource == 'recipe-library' and kwargs.get('section') == 'feature')
        if not feature_request:
            if not entitled(self.restaurant):
                raise PermissionDenied('Inventory requires the Growth operations package.')
            if not self.policy.enabled and self.resource not in {'settings', 'recipe-library'}:
                raise PermissionDenied('Inventory is disabled for this restaurant.')
        if self.resource in {'settings', 'suppliers', 'categories', 'material-archive', 'prices', 'recipes',
                             'dispositions', 'recipe-deductions', 'image-generation'} or (self.resource == 'materials' and request.method != 'GET'):
            self.require_manager()
        if self.resource in {'recipes', 'recipe-library'} and not self.policy.recipes_enabled and not feature_request:
            raise PermissionDenied('Recipes are disabled for this restaurant.')

    def require_manager(self):
        if not self.manager:
            raise PermissionDenied('Only a manager can perform this action.')

    def get_material(self, key, lock=False):
        queryset = material_rows(self.restaurant)
        return find(queryset.select_for_update(of=('self',)) if lock else queryset, key)

    def get_supplier(self, key):
        return find(supplier_rows(self.restaurant), key) if key else None

    def purchases(self):
        return InventoryPurchase.objects.filter(restaurant=self.restaurant).select_related(
            'supplier', 'created_by', 'received_by',
        ).prefetch_related('lines__material')

    def batches(self):
        queryset = InventoryBatch.objects.filter(material__restaurant=self.restaurant, material__archived_at__isnull=True,
                                                quantity_remaining__gt=0).select_related('material').order_by('expiry_date', 'purchase_date', 'pk')
        return queryset

    def movements(self):
        return InventoryMovement.objects.filter(material__restaurant=self.restaurant).select_related(
            'material__category', 'batch__purchase_line', 'actor', 'deduction',
        )

    def expiry_rows(self, batches, now):
        rows = [batch_data(batch, self.config, self.manager, now) for batch in batches]
        rows.sort(key=lambda item: (item['remainingDays'] is None, item['remainingDays'] or 0, item['purchaseDate'], str(item['id'])))
        seen = set()
        for row in rows:
            row['useFirst'] = row['status'] != 'Used up' and row['materialId'] not in seen
            if row['useFirst']:
                seen.add(row['materialId'])
        return rows

    def alerts(self, materials, minimums, batches):
        from category.models import Category
        station_role = self.request.user.role
        if not self.manager:
            recipe_lines = InventoryRecipeLine.objects.filter(material__restaurant=self.restaurant).select_related('item__category', 'recipe__item__category')
            stations = {}
            for line in recipe_lines:
                item = line.item or line.recipe.item
                if not item:
                    continue
                station = (item.category.menu_section == Category.MenuSection.BAR if self.request.query_params.get('portal') == 'qr'
                           else item.station_id == Item.Station.BAR)
                stations.setdefault(line.material_id, set()).add('bar' if station and self.restaurant.has_bar else 'kitchen')
            station = 'bar' if station_role == 'bartender' else 'kitchen'
            visible = {row.pk for row in materials if station in stations.get(row.pk, {'kitchen'})}
        else:
            visible = {row.pk for row in materials}
        alerts = []
        for material in materials:
            state = material_state(material.stock_quantity, minimums[material.pk])
            since = set_alert_state(self.restaurant, f'material:{material.pk}', state)
            if state != 'normal' and material.pk in visible:
                title = 'Out of stock' if state == 'out_of_stock' else 'Low stock'
                alerts.append({'id': f'{state}:{material.pk}', 'type': state, 'title': title, 'message': material.name,
                               'materialId': material.pk, 'unit': material.unit, 'currentQuantity': number(material.stock_quantity),
                               'minimumQuantity': number(minimums[material.pk]), 'since': since, 'suggestion': 'Review stock and reorder.'})
        for row in batches:
            state = row['status']
            since = set_alert_state(self.restaurant, f"batch:{row['id']}", state, initial_known=state != 'Fresh')
            if state in ('Expired', 'Use soon', 'Watch') and row['materialId'] in visible:
                alerts.append({'id': f"batch:{row['id']}", 'type': 'expired' if state == 'Expired' else 'expiring',
                               'title': state, 'message': row['material'], 'materialId': row['materialId'],
                               'batchNumber': row['batchNumber'], 'since': since,
                               'suggestion': 'Review this batch before use.' if state == 'Expired' else 'Use this batch first.'})
        priority = {'out_of_stock': 0, 'low_stock': 1, 'expired': 2, 'expiring': 3}
        return sorted(alerts, key=lambda alert: priority[alert['type']])

    def get(self, request, record_id=None):
        if self.resource == 'feature':
            return Response({'restaurantId': self.restaurant.pk, 'entitled': entitled(self.restaurant),
                             'enabled': self.policy.enabled, 'recipesEnabled': self.policy.recipes_enabled,
                             'currency': self.restaurant.currency},
                            headers={'Cache-Control': 'no-store'})
        if self.resource == 'image-generation':
            return Response({'enabled': False})
        if self.resource == 'settings':
            return Response(self.settings_data())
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
            entries = InventoryDeduction.objects.filter(restaurant=self.restaurant, status='deducted')[:300]
            return Response([deduction_data(entry, correctable=True) for entry in entries if entry.disposition or can_correct(entry)])
        if self.resource == 'reports':
            return self.get_report()
        now = timezone.now()
        if self.resource in {'expiry', 'batches'}:
            return Response(self.expiry_rows(self.batches(), now))
        if self.resource == 'materials' and record_id:
            material = self.get_material(record_id)
            batches = InventoryBatch.objects.filter(material=material).select_related('material')
            history = self.movements().filter(material=material)[:100]
            minimum = minimums_for(self.restaurant, self.config, [material])[material.pk]
            return Response({**material_data(material, minimum), 'batches': self.expiry_rows(batches, now),
                             'movements': [movement_data(entry, self.manager) for entry in history]})
        archived = request.query_params.get('archived') == 'true' and self.manager and self.resource == 'materials'
        materials = material_rows(self.restaurant, archived=archived).order_by('category__name', 'name')
        if self.resource == 'materials':
            search = request.query_params.get('search', '').strip()
            category = request.query_params.get('categoryId')
            if search:
                materials = materials.filter(Q(name__icontains=search) | Q(category__name__icontains=search))
            if category:
                materials = materials.filter(category_id=serializers.UUIDField().run_validation(category))
        materials = list(materials)
        minimums = minimums_for(self.restaurant, self.config, materials)
        rows = [material_data(item, minimums[item.pk]) for item in materials]
        if self.resource == 'materials':
            return Response(rows)
        batches = list(self.batches())
        batch_rows = self.expiry_rows(batches, now)
        alerts = self.alerts(materials, minimums, batch_rows)
        if self.resource == 'alerts':
            return Response(alerts, headers={'Cache-Control': 'no-store'})
        if self.resource != 'overview':
            raise NotFound()
        summary = {'materials': len(rows), 'lowStock': sum(row['status'] == 'low_stock' for row in rows),
                   'outOfStock': sum(row['status'] == 'out_of_stock' for row in rows),
                   'expiring': sum(row['status'] == 'Use soon' for row in batch_rows), 'expired': sum(row['status'] == 'Expired' for row in batch_rows)}
        if self.manager:
            summary.update(inventoryValue=number(sum((item.quantity_remaining * (item.unit_cost or ZERO) for item in batches), ZERO).quantize(CENT)),
                           valueAtRisk=number(sum((Decimal(row['valueAtRisk']) for row in batch_rows), ZERO)))
        payload = {'restaurant': self.restaurant.resturent_name, 'categories': [category_data(item) for item in
                   InventoryCategory.objects.filter(restaurant=self.restaurant)], 'materials': rows, 'batches': batch_rows,
                   'summary': summary, 'alerts': alerts,
                   'recentPurchases': [purchase_data(item, self.manager) for item in self.purchases()[:5]]}
        if self.manager:
            payload['currency'] = self.restaurant.currency
            payload['needsRecipe'] = [deduction_data(item) for item in InventoryDeduction.objects.filter(
                restaurant=self.restaurant, status='needs_recipe',
            )[:50]]
        return Response(payload, headers={'Cache-Control': 'no-store'})

    def settings_data(self):
        country = self.restaurant.country.strip().upper() or self.restaurant.region
        tax_label = {'UAE': 'TRN', 'UNITED ARAB EMIRATES': 'TRN', 'UK': 'VAT number', 'GB': 'VAT number',
                     'IE': 'VAT number', 'IRELAND': 'VAT number', 'GH': 'TIN', 'GHANA': 'TIN'}.get(country, 'Tax registration number')
        return {**self.config, 'enabled': self.policy.enabled, 'inventoryEnabled': self.policy.enabled,
                'recipesEnabled': self.policy.recipes_enabled, 'autoRecipeDeduction': True,
                'currency': self.restaurant.currency, 'taxLabel': tax_label, 'emailStatus': 'not_connected',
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
        if resource == 'image-generation':
            return Response({'detail': 'Material image generation is not configured.'}, status=503)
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
            if InventoryRecipeLine.objects.filter(material=material).exists():
                raise InventoryConflict('Remove the material from its recipes before archiving it.')
            material.archived_at = timezone.now()
            material.save(update_fields=['archived_at'])
            return Response(status=204)
        if resource in {'add-stock', 'usage', 'count'}:
            return self.change_stock(record_id)
        if resource == 'purchases':
            return self.create_purchase()
        if resource == 'receive':
            purchase = find(self.purchases().select_for_update(of=('self',)), record_id)
            self.receive_purchase(purchase)
            return Response(purchase_data(purchase, self.manager, detail=True))
        if resource == 'dispositions':
            data = validate(DispositionInput, request.data)
            records = InventoryDeduction.objects.select_for_update().filter(
                restaurant=self.restaurant, status='deducted', order_item_id=record_id,
            )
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
            correct_deduction(entry, data['disposition'], data['note'], request.user)
            return Response(deduction_data(entry))
        raise NotFound()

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
            incoming = request.data
            if 'settings' in incoming:
                embedded = incoming['settings']
                if not isinstance(embedded, dict):
                    raise ValidationError('Enter valid inventory settings.')
                incoming = {**embedded, **({'enabled': incoming['inventoryEnabled']} if 'inventoryEnabled' in incoming else {})}
            data = validate(SettingsInput, incoming)
            policy.enabled = data.pop('enabled', policy.enabled)
            policy.recipes_enabled = data.pop('recipesEnabled', policy.recipes_enabled)
            config = {**DEFAULTS, **policy.config, **data}
            if config['expiryWatchDays'] <= config['expirySoonDays']:
                raise ValidationError('The watch window must be longer than the use soon window.')
            policy.config = config
            policy.save()
            self.policy, self.config = policy, config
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
        material = self.get_material(key, lock=True) if key else InventoryMaterial(restaurant=self.restaurant)
        if key and data.get('unit', material.unit) != material.unit and (
            material.stock_quantity or InventoryRecipeLine.objects.filter(material=material).exists()
        ):
            raise InventoryConflict('Clear stock and remove recipe links before changing the unit.')
        if 'categoryId' in data:
            material.category = find(InventoryCategory.objects.filter(restaurant=self.restaurant), data['categoryId'])
        if 'preferredSupplierId' in data:
            material.preferred_supplier = self.get_supplier(data['preferredSupplierId'])
        fields = {'name': 'name', 'unit': 'unit', 'image': 'image', 'minimumQuantity': 'minimum_quantity', 'shelfLifeDays': 'shelf_life_days'}
        for field, target in fields.items():
            if field in data:
                setattr(material, target, data[field])
        material.save()
        if data.get('initialQuantity'):
            receive(material, data['initialQuantity'], self.request.user, timezone.now(), supplier=material.preferred_supplier,
                    unit_cost=data.get('initialUnitCost'), expiry_date=data.get('initialExpiryDate'))
        else:
            from .inventory_stock import sync_material
            sync_material(material)
        return Response(material_data(material), status=200 if key else 201)

    def change_stock(self, key):
        data = validate({'add-stock': DeliveryInput, 'usage': UsageInput, 'count': CountInput}[self.resource], self.request.data)
        material = self.get_material(key or data['materialId'], lock=True)
        actor = self.request.user
        if not self.manager and any(field in data for field in ('unitCost', 'recordedAt', 'purchaseDate')):
            raise PermissionDenied('Only a manager can set costs or backdate a stock movement.')
        stamp = data.get('recordedAt', timezone.now())
        reason, note = data['reason'], data['note']
        before = material.stock_quantity
        if self.resource == 'add-stock':
            receive(material, data['quantity'], actor, stamp, reason=reason, note=note, unit_cost=data.get('unitCost'),
                    purchase_date=data.get('purchaseDate'), expiry_date=data.get('expiryDate'), supplier=self.get_supplier(data.get('supplierId')))
        elif self.resource == 'count':
            difference = data['countedQuantity'] - before
            if difference > ZERO:
                receive(material, difference, actor, stamp, kind='count_correction', reason=reason, note=note)
            if difference < ZERO:
                consume(material, -difference, 'count_correction', reason, actor, stamp, note)
            return Response({'before': number(before), 'after': number(material.stock_quantity), 'difference': number(difference)})
        else:
            exceeded = consume(material, data['quantity'], 'waste' if reason in WASTE_REASONS else 'usage', reason, actor, stamp, note)
            return Response({'material': material_data(material), 'alert': 'Usage exceeded recorded stock' if exceeded else None})
        return Response(material_data(material), status=201)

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
        material_by_id = material_rows(self.restaurant).filter(pk__in=material_ids).in_bulk()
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
        ids = {line.material_id for line in lines}
        records = material_rows(self.restaurant).filter(pk__in=ids).select_for_update(of=('self',)).order_by('pk')
        materials = {material.pk: material for material in records}
        if len(materials) != len(ids):
            raise InventoryConflict('A material in this draft has been archived.')
        stamp = timezone.now()
        purchase_date = timezone.localtime(purchase.purchase_date).date()
        for line in lines:
            receive(materials[line.material_id], line.quantity, self.request.user, stamp, kind='delivery',
                    reason='Delivery received', note=purchase.note, unit_cost=line.unit_price, purchase_line=line,
                    supplier=purchase.supplier, purchase_date=purchase_date, expiry_date=line.expiry_date)
        purchase.status, purchase.received_by, purchase.received_at = 'received', self.request.user, stamp
        purchase.save(update_fields=['status', 'received_by', 'received_at'])

    def save_prices(self, key):
        purchase = find(self.purchases().select_for_update(of=('self',)), key)
        if purchase.status != 'received':
            raise InventoryConflict('Receive the purchase before correcting prices.')
        data = validate(PricesInput, self.request.data)
        lines = {row.pk: row for row in purchase.lines.all()}
        if any(item['id'] not in lines for item in data['lines']):
            raise ValidationError('Select lines from this purchase.')
        material_ids = {line.material_id for line in lines.values()}
        list(InventoryMaterial.objects.select_for_update().filter(pk__in=material_ids).order_by('pk'))
        for item in data['lines']:
            line = lines[item['id']]
            line.unit_price = price = item['unitPrice']
            line.save(update_fields=['unit_price'])
            InventoryBatch.objects.filter(purchase_line=line).update(unit_cost=price)
            for row in InventoryMovement.objects.filter(batch__purchase_line=line):
                row.unit_cost = price
                row.total_cost = (abs(row.quantity_change) * price).quantize(CENT) if price is not None else None
                row.save(update_fields=['unit_cost', 'total_cost'])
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
        if kind in {'purchases', 'supplier-purchases'}:
            rows = self.purchases()
            if supplier:
                rows = rows.filter(supplier_id=supplier)
            if start:
                rows = rows.filter(purchase_date__date__gte=start)
            if end:
                rows = rows.filter(purchase_date__date__lte=end)
            return Response([purchase_data(purchase, True) for purchase in rows[:5000]])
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
                return Response(self.expiry_rows(batches[:5000], timezone.now()))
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
            entries = entries.filter(movement_type='usage')
        elif kind in {'waste', 'expenses'}:
            entries = entries.filter(movement_type__in=['waste', 'recipe_waste'])
        if selected:
            entries = entries.filter(material_id=selected)
        if category:
            entries = entries.filter(material__category_id=category)
        if supplier:
            entries = entries.filter(batch__supplier_id=supplier)
        if query.get('staff'):
            staff = query['staff']
            entries = entries.filter(Q(actor__username__icontains=staff) | Q(actor__first_name__icontains=staff) | Q(actor__last_name__icontains=staff))
        if start:
            entries = entries.filter(recorded_at__date__gte=start)
        if end:
            entries = entries.filter(recorded_at__date__lte=end)
        return Response([movement_data(entry, self.manager) for entry in entries[:5000]])
