from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .inventory_models import (
    InventoryAlertState, InventoryBatch, InventoryDeduction, InventoryMaterial,
    InventoryMovement, InventoryOrderDeduction, InventoryRecipeLine, InventorySettings,
)


class InventoryConflict(APIException):
    status_code = 409


DEFAULTS = {
    'expirySoonDays': 7, 'expiryWatchDays': 30, 'lowStockMode': 'minimum', 'digestTime': '09:00',
    'alertTypes': ['out_of_stock', 'low_stock', 'expiring', 'expired'], 'alertEmails': [],
}
USAGE_REASONS = ('Kitchen use', 'Staff meal', 'Complimentary', 'Wastage', 'Testing', 'Damaged', 'Expired', 'Order use')
WASTE_REASONS = {'Wastage', 'Damaged', 'Expired'}
UNITS = {'g': ('mass', 1), 'kg': ('mass', 1000), 'ml': ('volume', 1), 'l': ('volume', 1000), 'pieces': ('count', 1)}
ZERO = Decimal('0')
PRECISION = Decimal('0.0001')
CENT = Decimal('0.01')


def entitled(restaurant):
    licence = getattr(restaurant, 'operations_licence', None)
    if licence:
        return licence.package_id == 'Growth'
    return restaurant.plan in {'pro', 'enterprise'}


def settings_for(restaurant):
    return InventorySettings.objects.filter(restaurant=restaurant).first() or InventorySettings(restaurant=restaurant)


def config_for(restaurant):
    return {**DEFAULTS, **settings_for(restaurant).config}


def inventory_enabled(restaurant):
    return restaurant.status == 'active' and entitled(restaurant) and settings_for(restaurant).enabled


def converted(quantity, source, target):
    dimension, factor = UNITS[source]
    other, target_factor = UNITS[target]
    if dimension != other:
        raise ValueError('Choose a unit compatible with the inventory material.')
    return (Decimal(quantity) * factor / target_factor).quantize(PRECISION, rounding=ROUND_HALF_UP)


def code(prefix, value):
    return f'{prefix}-{str(value).split("-")[0].upper()}'


def batches_for(material):
    return material.batches.order_by(F('expiry_date').asc(nulls_last=True), 'purchase_date', 'created_at', 'pk')


def daily_usage(restaurant):
    cutoff = timezone.now() - timedelta(days=14)
    usage = InventoryMovement.objects.filter(
        material__restaurant=restaurant, recorded_at__gte=cutoff, movement_type__in=['usage', 'waste', 'recipe_usage'],
        quantity_change__lt=0,
    ).values('material_id').annotate(total=Sum('quantity_change'))
    return {row['material_id']: -row['total'] / 14 for row in usage}


def minimums_for(restaurant, config, materials):
    minimums = {material.pk: material.minimum_quantity for material in materials}
    if config['lowStockMode'] != 'average_usage':
        return minimums
    cutoff = timezone.now() - timedelta(days=14)
    if not InventoryMovement.objects.filter(material__restaurant=restaurant, recorded_at__lte=cutoff).exists():
        return minimums
    averages = daily_usage(restaurant)
    return {pk: (averages.get(pk, ZERO) * 7).quantize(PRECISION) for pk in minimums}


def material_state(quantity, minimum):
    if quantity <= 0:
        return 'out_of_stock'
    return 'low_stock' if minimum > 0 and quantity <= minimum else 'normal'


def set_alert_state(restaurant, key, value, *, initial_known=False):
    now = timezone.now()
    row, created = InventoryAlertState.objects.get_or_create(
        restaurant=restaurant, key=key,
        defaults={'state': value, 'since': now if initial_known and value != 'normal' else None},
    )
    if created or row.state == value:
        return row.since
    # Use a conditional update so parallel evaluators cannot replace an established timestamp.
    stamp = now if value != 'normal' else None
    changed = InventoryAlertState.objects.filter(pk=row.pk, state=row.state).update(state=value, since=stamp)
    return stamp if changed else InventoryAlertState.objects.get(pk=row.pk).since


def sync_material(material):
    config = config_for(material.restaurant)
    minimum = minimums_for(material.restaurant, config, [material])[material.pk]
    set_alert_state(material.restaurant, f'material:{material.pk}', material_state(material.stock_quantity, minimum), initial_known=True)


def movement(material, change, kind, reason, actor, stamp, note='', batch=None, deduction=None, disposition=None):
    before = material.stock_quantity
    material.stock_quantity += change
    cost = batch.unit_cost if batch else None
    return InventoryMovement.objects.create(
        material=material, batch=batch, movement_type=kind, reason=reason, quantity_change=change,
        quantity_before=before, quantity_after=material.stock_quantity, unit_cost=cost,
        total_cost=(abs(change) * cost).quantize(CENT, rounding=ROUND_HALF_UP) if cost is not None else None,
        actor=actor, recorded_at=stamp, note=note, deduction=deduction, disposition_quantity=disposition,
    )


def receive(material, quantity, actor, stamp, *, kind='opening_stock', reason='Opening stock', note='',
            unit_cost=None, purchase_date=None, expiry_date=None, supplier=None, purchase_line=None, deduction=None):
    purchase_date = purchase_date or material.restaurant.service_date()
    if expiry_date is None and material.shelf_life_days is not None:
        expiry_date = purchase_date + timedelta(days=material.shelf_life_days)
    batch = InventoryBatch.objects.create(
        material=material, quantity_received=quantity, quantity_remaining=max(ZERO, quantity + min(ZERO, material.stock_quantity)),
        unit_cost=unit_cost, purchase_date=purchase_date, expiry_date=expiry_date, supplier=supplier, purchase_line=purchase_line,
    )
    movement(material, quantity, kind, reason, actor, stamp, note, batch, deduction)
    material.save(update_fields=['stock_quantity'])
    sync_material(material)
    return batch


def consume(material, quantity, kind, reason, actor, stamp, note='', deduction=None):
    remaining = quantity
    for batch in batches_for(material).filter(quantity_remaining__gt=0).select_for_update():
        taken = min(batch.quantity_remaining, remaining)
        batch.quantity_remaining -= taken
        batch.save(update_fields=['quantity_remaining'])
        movement(material, -taken, kind, reason, actor, stamp, note, batch, deduction)
        remaining -= taken
        if not remaining:
            break
    if remaining:
        movement(material, -remaining, kind, reason, actor, stamp, note, deduction=deduction)
    material.save(update_fields=['stock_quantity'])
    sync_material(material)
    return remaining > 0


def snapshots_for(restaurant, items):
    if not inventory_enabled(restaurant) or not settings_for(restaurant).recipes_enabled:
        return {}

    # Read recipe metadata and material links in a single query so a concurrent edit
    # cannot mix a new set of ingredient rows with the old recipe metadata.
    links = InventoryRecipeLine.objects.filter(
        Q(recipe__restaurant=restaurant, recipe__item_id__in=items) |
        Q(item__restaurant=restaurant, item_id__in=items),
    ).select_related('recipe', 'material').order_by(F('recipe__created_at').asc(nulls_last=True), 'recipe_id', 'pk')
    recipes, ingredients = {}, {}
    for line in links:
        item_id = line.recipe.item_id if line.recipe_id else line.item_id
        recipe = recipes.setdefault(item_id, line.recipe)
        if line.recipe_id == (recipe.pk if recipe else None):
            ingredients.setdefault(item_id, []).append(snapshot_ingredient(line))

    snapshots = {}
    for item_id, item in items.items():
        recipe = recipes.get(item_id)
        portions = ingredients.get(item_id, [])
        missing = [row['materialName'] for row in portions if not row['materialId']]
        snapshots[item_id] = {
            'menuItemId': item_id, 'menuItemName': item.item_name,
            'recipeId': str(recipe.pk) if recipe else None, 'recipeName': recipe.name if recipe else None,
            'complete': bool(portions) and not missing, 'missingRecipe': not portions,
            'ingredients': portions, 'missingIngredients': missing,
        }
    return snapshots


def snapshot_ingredient(line):
    material = line.material
    return {'materialId': str(material.pk) if material and not material.archived_at else None,
            'materialName': material.name if material else line.name,
            'quantityPerPortion': str(line.quantity) if line.quantity is not None else None,
            'unit': line.unit, 'materialUnit': material.unit if material else None}


def snapshot_ingredients(snapshot):
    # Orders sent before Phase 7 stored the ingredient list without its envelope.
    return snapshot if isinstance(snapshot, list) else snapshot['ingredients']


def plan_deduction(snapshot, count, materials):
    ingredients = snapshot_ingredients(snapshot)
    if isinstance(snapshot, dict) and not snapshot['complete']:
        return {}, {'reason': 'missing_recipe' if snapshot['missingRecipe'] else 'incomplete_recipe',
                    'missingIngredients': snapshot['missingIngredients'], 'exceeded': False}
    missing = []
    portions = {}
    for link in ingredients:
        key = link['materialId']
        name = link.get('name') or link.get('materialName') or 'Ingredient'
        if not key:
            missing.append(name)
            continue
        if key not in materials:
            raise InventoryConflict('A recipe material from this order is no longer available.')
        try:
            quantity = link.get('quantityPerPortion', link.get('quantity'))
            part = converted(Decimal(quantity) * count, link['unit'], materials[key].unit)
        except (ValueError, InvalidOperation, TypeError, KeyError):
            missing.append(name)
            continue
        if part <= ZERO:
            missing.append(name)
            continue
        portions[key] = portions.get(key, ZERO) + part
    if missing or not ingredients:
        return {}, {'reason': 'incomplete_recipe' if ingredients else 'missing_recipe',
                    'missingIngredients': missing, 'exceeded': False}
    return portions, {'exceeded': False}


def deduct_served(order, source, actor):
    restaurant = order.restaurant
    if not inventory_enabled(restaurant) or not settings_for(restaurant).recipes_enabled:
        return
    lines = order.lines.all() if source == 'staff' else order.order_items.select_related('item')
    lines = [line for line in lines if line.recipe_snapshot is not None]
    if not lines:
        return
    order_id = str(order.pk)
    scope = InventoryDeduction.objects.filter(restaurant=restaurant, order_source=source, order_id=order_id)
    processed = set(scope.values_list('order_item_id', flat=True))
    pending = [line for line in lines if line.pk not in processed]
    if not pending:
        return

    # A delivery can consume several materials. Always lock them in the same order.
    keys = {link['materialId'] for line in pending for link in snapshot_ingredients(line.recipe_snapshot) if link['materialId']}
    materials = {str(item.pk): item for item in InventoryMaterial.objects.select_for_update().filter(
        pk__in=keys, restaurant=restaurant,
    ).order_by('pk')}
    table = order.session.table if source == 'staff' else order.device
    stamp = timezone.now()
    for line in pending:
        snapshot = line.recipe_snapshot
        name = line.item_name if source == 'staff' else (line.item_name_snapshot or line.item.item_name)
        if isinstance(snapshot, dict):
            name = snapshot['menuItemName']
        portions, details = plan_deduction(snapshot, line.quantity, materials)
        details.update(tableId=table.pk, tableName=table.table_name, tableNumber=table.table_number)
        if isinstance(snapshot, dict):
            details.update(recipeId=snapshot['recipeId'], recipeName=snapshot['recipeName'])
        entry, created = InventoryDeduction.objects.get_or_create(
            restaurant=restaurant, order_source=source, order_item_id=line.pk,
            defaults={'order_id': order_id, 'menu_item_id': snapshot['menuItemId'] if isinstance(snapshot, dict) else line.item_id,
                      'status': 'deducted' if portions else 'needs_recipe', 'item_name': name, 'details': details},
        )
        if created and portions:
            shortages = []
            for key, quantity in portions.items():
                if consume(materials[key], quantity, 'recipe_usage', 'Order use', actor, stamp, deduction=entry):
                    shortages.append(key)
            if shortages:
                entry.details = {**details, 'exceeded': True, 'shortageMaterialIds': shortages}
                entry.save(update_fields=['details'])

    counts = scope.aggregate(deducted=Count('pk', filter=Q(status='deducted')), unresolved=Count('pk', filter=~Q(status='deducted')))
    InventoryOrderDeduction.objects.update_or_create(
        restaurant=restaurant, order_source=source, order_id=order_id,
        defaults={'table_id': table.pk, 'table_name': table.table_name, 'table_number': table.table_number or '',
                  'status': 'unresolved' if counts['unresolved'] else 'deducted', 'deducted_items': counts['deducted'],
                  'unresolved_items': counts['unresolved'], 'exceeded': scope.filter(details__exceeded=True).exists()},
    )


def correct_deduction(entry, action, note, actor):
    if entry.disposition:
        raise InventoryConflict('Stock for this served item has already been reviewed.')
    used = list(entry.movements.filter(movement_type='recipe_usage').select_related('batch').order_by('material_id', 'pk'))
    if not used:
        raise ValidationError('No linked stock was deducted for this item.')
    materials = InventoryMaterial.objects.select_for_update().filter(pk__in={row.material_id for row in used}).order_by('pk')
    by_id = {material.pk: material for material in materials}
    stamp = timezone.now()
    for row in used:
        material = by_id[row.material_id]
        quantity = -row.quantity_change
        if action == 'returned':
            if row.batch_id:
                batch = InventoryBatch.objects.select_for_update().get(pk=row.batch_id)
                batch.quantity_remaining += max(ZERO, quantity + min(ZERO, material.stock_quantity))
                batch.save(update_fields=['quantity_remaining'])
                movement(material, quantity, 'recipe_return', 'Returned from order', actor, stamp, note, batch, entry, quantity)
                material.save(update_fields=['stock_quantity'])
                sync_material(material)
            else:
                receive(material, quantity, actor, stamp, kind='recipe_return', reason='Returned from order', note=note, deduction=entry)
        else:
            movement(material, ZERO, 'recipe_waste', 'Served item recorded as waste', actor, stamp, note, row.batch, entry, quantity)
    entry.disposition = action
    entry.disposition_note = note
    entry.disposition_by = actor
    entry.disposition_at = stamp
    entry.save(update_fields=['disposition', 'disposition_note', 'disposition_by', 'disposition_at'])
