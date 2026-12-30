"""The stock ledger: batches, movements, recipe snapshots and deductions."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4

from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from accounts.models import User
from .inventory_access import config_for, module_active
from .inventory_models import (
    InventoryBatch, InventoryDeduction, InventoryMaterial, InventoryMovement, InventoryOrderDeduction,
    InventoryRecipe, InventoryRecipeLine, InventorySettings, InventoryUntrackedItem,
)


class InventoryConflict(APIException):
    status_code = 409


Type = InventoryMovement.Type
# How each manual reason is recorded.
USAGE_TYPES = {
    'Kitchen use': Type.USE, 'Staff meal': Type.WASTE, 'Complimentary': Type.COMP, 'Wastage': Type.WASTE,
    'Testing': Type.USE, 'Damaged': Type.WASTE, 'Expired': Type.WASTE, 'Order use': Type.USE, 'Transfer out': Type.USE,
}
CONSUMPTION = [Type.SALE, Type.COMP, Type.WRITE_OFF, Type.WASTE, Type.REFIRE, Type.USE]
UNITS = {'g': ('mass', 1), 'kg': ('mass', 1000), 'ml': ('volume', 1), 'l': ('volume', 1000), 'pieces': ('count', 1)}
ZERO = Decimal('0')
PRECISION = Decimal('0.000001')
CENT = Decimal('0.01')


def lock_stock(restaurant):
    """Serialise stock changes for one restaurant.

    Every stock change takes this lock before any material row, so two payments,
    a delivery and a count can never deadlock or read a stale quantity.
    """
    InventorySettings.objects.get_or_create(restaurant=restaurant)
    return InventorySettings.objects.select_for_update().get(restaurant=restaurant)


def rounded(quantity):
    return quantity.quantize(PRECISION, rounding=ROUND_HALF_UP)


def converted(quantity, source, target):
    dimension, factor = UNITS[source]
    other, target_factor = UNITS[target]
    if dimension != other:
        raise ValueError('Choose a unit compatible with the inventory material.')
    return rounded(Decimal(quantity) * factor / target_factor)


def stock_needed(quantity, unit, material_unit, yield_percent=100):
    """Stock that must leave the shelf to end up with a usable recipe amount."""
    dimension, factor = UNITS[unit]
    other, target_factor = UNITS[material_unit]
    if dimension != other:
        raise ValueError('Choose a unit compatible with the inventory material.')
    return rounded(Decimal(quantity) * factor * 100 / (target_factor * Decimal(yield_percent or 100)))


def code(prefix, value):
    return f'{prefix}-{str(value).split("-")[0].upper()}'


def batches_for(material):
    return material.batches.order_by(F('expiry_date').asc(nulls_last=True), 'purchase_date', 'created_at', 'pk')


def daily_usage(restaurant):
    cutoff = timezone.now() - timedelta(days=14)
    usage = InventoryMovement.objects.filter(
        material__restaurant=restaurant, recorded_at__gte=cutoff, movement_type__in=CONSUMPTION, quantity_change__lt=0,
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
    return {pk: rounded(averages.get(pk, ZERO) * 7) for pk in minimums}


def movement(material, change, kind, reason, actor, stamp, note='', batch=None, deduction=None, disposition=None, payment=''):
    before = material.stock_quantity
    material.stock_quantity += change
    cost = batch.unit_cost if batch and batch.unit_cost is not None else material.unit_cost
    return InventoryMovement.objects.create(
        material=material, batch=batch, movement_type=kind, reason=reason, quantity_change=change,
        quantity_before=before, quantity_after=material.stock_quantity, unit_cost=cost,
        total_cost=(abs(change or disposition or ZERO) * cost).quantize(CENT, rounding=ROUND_HALF_UP) if cost is not None else None,
        actor=actor, recorded_at=stamp, note=note, deduction=deduction, disposition_quantity=disposition, payment_ref=payment,
    )


def refresh_cost(material, method=None):
    """Recalculate the cost of a material from its deliveries, using the chosen method."""
    method = method or config_for(material.restaurant)['costMethod']
    priced = material.batches.filter(unit_cost__isnull=False)
    if method == 'average':
        left = priced.filter(quantity_remaining__gt=0).aggregate(
            quantity=Sum('quantity_remaining'), value=Sum(F('quantity_remaining') * F('unit_cost')),
        )
        if left['quantity']:
            material.unit_cost = rounded(Decimal(left['value']) / left['quantity'])
            return
    latest = priced.order_by('-purchase_date', '-created_at').first()
    if latest:
        material.unit_cost = latest.unit_cost


def receive(material, quantity, actor, stamp, *, kind=Type.DELIVERY, reason='Delivery received', note='',
            unit_cost=None, purchase_date=None, expiry_date=None, supplier=None, purchase_line=None, deduction=None):
    purchase_date = purchase_date or material.restaurant.service_date()
    if expiry_date is None and material.shelf_life_days is not None:
        expiry_date = purchase_date + timedelta(days=material.shelf_life_days)
    batch = InventoryBatch.objects.create(
        material=material, quantity_received=quantity, quantity_remaining=max(ZERO, quantity + min(ZERO, material.stock_quantity)),
        unit_cost=unit_cost, purchase_date=purchase_date, expiry_date=expiry_date, supplier=supplier, purchase_line=purchase_line,
    )
    movement(material, quantity, kind, reason, actor, stamp, note, batch, deduction)
    if unit_cost is not None:
        refresh_cost(material)
    if kind == Type.DELIVERY:
        material.last_purchase_date = max(filter(None, (material.last_purchase_date, purchase_date)))
    material.save(update_fields=['stock_quantity', 'unit_cost', 'last_purchase_date'])
    return batch


def consume(material, quantity, kind, reason, actor, stamp, note='', deduction=None, payment=''):
    """Take stock from the earliest expiry first. Returns True when stock went below zero."""
    remaining = quantity
    for batch in batches_for(material).filter(quantity_remaining__gt=0).select_for_update():
        taken = min(batch.quantity_remaining, remaining)
        batch.quantity_remaining -= taken
        batch.save(update_fields=['quantity_remaining'])
        movement(material, -taken, kind, reason, actor, stamp, note, batch, deduction, payment=payment)
        remaining -= taken
        if not remaining:
            break
    if remaining:
        movement(material, -remaining, kind, reason, actor, stamp, note, deduction=deduction, payment=payment)
    material.save(update_fields=['stock_quantity'])
    return remaining > 0


# Recipe snapshots ---------------------------------------------------------

def snapshots_for(restaurant, items):
    """Copy the current recipe of each item. Orders keep this copy for good."""
    if not items or not module_active(restaurant):
        return {}

    # Read recipe metadata and material links in a single query so a concurrent edit
    # cannot mix a new set of ingredient rows with the old recipe metadata.
    links = InventoryRecipeLine.objects.filter(
        Q(recipe__restaurant=restaurant, recipe__item_id__in=items, recipe__active=True) |
        Q(item__restaurant=restaurant, item_id__in=items),
    ).select_related('recipe', 'material').prefetch_related('recipe__options__material').order_by(
        F('recipe__created_at').asc(nulls_last=True), 'recipe_id', 'pk')
    untracked = set(InventoryUntrackedItem.objects.filter(item_id__in=items).values_list('item_id', flat=True))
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
            'notTracked': item_id in untracked, 'ingredients': portions, 'missingIngredients': missing,
            'options': [{'option': extra.option, 'value': extra.value, **snapshot_ingredient(extra)}
                        for extra in (recipe.options.all() if recipe else ())],
        }
    return snapshots


def snapshot_ingredient(line):
    material = line.material
    return {'materialId': str(material.pk) if material and not material.archived_at else None,
            'materialName': material.name if material else line.name,
            'quantityPerPortion': str(line.quantity) if line.quantity is not None else None,
            'yieldPercent': str(material.yield_percent) if material else '100',
            'unit': line.unit, 'materialUnit': material.unit if material else None}


def snapshot_ingredients(snapshot):
    # Older orders stored the ingredient list without its envelope.
    return snapshot if isinstance(snapshot, list) else snapshot['ingredients']


def snapshot_options(snapshot, chosen):
    """The option adjustments of a snapshot that match what the guest picked."""
    if not isinstance(snapshot, dict):
        return []
    return [row for row in snapshot.get('options', []) if (chosen or {}).get(row['option']) == row['value']]


def material_keys(snapshot):
    rows = snapshot_ingredients(snapshot) + (snapshot.get('options', []) if isinstance(snapshot, dict) else [])
    return {row['materialId'] for row in rows if row['materialId']}


def plan_deduction(snapshot, count, materials, chosen=None):
    """Work out the stock each material loses for a number of portions."""
    ingredients = snapshot_ingredients(snapshot)
    if isinstance(snapshot, dict) and not snapshot['complete']:
        return {}, {'reason': 'missing_recipe' if snapshot['missingRecipe'] else 'incomplete_recipe',
                    'missingIngredients': snapshot['missingIngredients'], 'exceeded': False}
    missing = []
    portions = {}
    for link in [*ingredients, *snapshot_options(snapshot, chosen)]:
        name = link.get('name') or link.get('materialName') or 'Ingredient'
        material = materials.get(link['materialId'])
        if not material:
            missing.append(name)
            continue
        try:
            amount = Decimal(link.get('quantityPerPortion', link.get('quantity')))
            part = stock_needed(amount * count, link['unit'], material.unit, link.get('yieldPercent', 100))
        except (ValueError, InvalidOperation, TypeError, KeyError):
            missing.append(name)
            continue
        if part <= ZERO and 'option' not in link:
            missing.append(name)
            continue
        portions[link['materialId']] = portions.get(link['materialId'], ZERO) + part
    if missing or not ingredients:
        return {}, {'reason': 'incomplete_recipe' if ingredients else 'missing_recipe',
                    'missingIngredients': missing, 'exceeded': False}
    return {key: amount for key, amount in portions.items() if amount > ZERO}, {'exceeded': False}


# Deductions ---------------------------------------------------------------

def line_movement(line):
    """Movement type and reason of an order line, based on why it was free."""
    reason = getattr(line, 'complimentary_reason', '')
    if not reason:
        if not line.price and line.item and line.item.price > 0:
            return Type.COMP, '100% discount'
        return Type.SALE, 'Order paid'
    lowered = reason.lower()
    if 'staff meal' in lowered:
        return Type.WASTE, 'Staff meal'
    if 'refire' in lowered or 'remake' in lowered:
        return Type.REFIRE, 'Refire'
    return Type.COMP, reason


def order_lines(order, source):
    return list(order.lines.all() if source == 'staff' else order.order_items.select_related('item'))


def deduct_entry(entry, portions, details, materials, kind, reason, actor, stamp, note='', payment=''):
    shortages = []
    for key, quantity in portions.items():
        if consume(materials[key], quantity, kind, reason, actor, stamp, note, entry, payment):
            shortages.append(key)
    if shortages:
        entry.details = {**details, 'exceeded': True, 'shortageMaterialIds': shortages}
        entry.save(update_fields=['details'])


def lock_materials(restaurant, keys):
    return {str(row.pk): row for row in InventoryMaterial.objects.select_for_update(of=('self',)).select_related(
        'restaurant').filter(pk__in=keys, restaurant=restaurant).order_by('pk')}


def payment_actor(payment):
    """The team member who recorded a payment, or None when the guest paid."""
    origin, _, key = (payment.created_by or '').partition(':')
    return User.objects.filter(pk=key).first() if origin in ('cashier', 'staff') and key.isdigit() else None


def deduct_order(order, source, actor=None, write_off=False, note=''):
    """Deduct every line of an order once. The caller decides that it is due.

    The unique key on the order line makes a repeat, a retry or a second
    payment a no-op.
    """
    restaurant = order.restaurant
    lock_stock(restaurant)
    order_id = str(order.pk)
    scope = InventoryDeduction.objects.filter(restaurant=restaurant, order_source=source, order_id=order_id)
    processed = set(scope.values_list('order_item_id', flat=True))
    pending = [line for line in order_lines(order, source) if line.pk not in processed]
    if not pending:
        return []
    keys = {key for line in pending if line.recipe_snapshot is not None for key in material_keys(line.recipe_snapshot)}
    # An order can use several materials. Always lock them in the same order.
    materials = lock_materials(restaurant, keys)
    table = order.session.table if source == 'staff' else order.device
    payment = ''
    if source == 'qr' and not write_off:
        completed = order.payments.filter(status='completed').order_by('-pk').first()
        if completed:
            payment, actor = str(completed.pk), actor or payment_actor(completed)
    stamp = timezone.now()
    for line in pending:
        snapshot = line.recipe_snapshot
        chosen = getattr(line, 'selected_options', None) or {}
        name = line.item_name if source == 'staff' else (line.item_name_snapshot or line.item.item_name)
        menu_item = line.item_id
        details = {'tableId': table.pk, 'tableName': table.table_name, 'tableNumber': table.table_number, 'options': chosen}
        if isinstance(snapshot, dict):
            name, menu_item = snapshot['menuItemName'], snapshot['menuItemId']
            details.update(recipeId=snapshot['recipeId'], recipeName=snapshot['recipeName'])
        kind, reason = (Type.WRITE_OFF, 'Served but never paid') if write_off else line_movement(line)
        portions, status = {}, 'needs_recipe'
        if snapshot is None:
            details.update(reason='missing_snapshot', missingIngredients=[], exceeded=False)
        elif isinstance(snapshot, dict) and snapshot.get('notTracked'):
            status = 'not_tracked'
        else:
            portions, outcome = plan_deduction(snapshot, line.quantity, materials, chosen)
            details.update(outcome)
            status = 'deducted' if portions else 'needs_recipe'
        entry = InventoryDeduction.objects.create(
            restaurant=restaurant, order_source=source, order_item_id=line.pk, order_id=order_id, menu_item_id=menu_item,
            status=status, item_name=name, details=details, movement_type=kind, quantity=line.quantity,
            revenue=ZERO if write_off else line.price * line.quantity,
        )
        deduct_entry(entry, portions, details, materials, kind, reason, actor, stamp, note, payment)

    counts = scope.aggregate(deducted=Count('pk', filter=Q(status='deducted')), unresolved=Count('pk', filter=Q(status='needs_recipe')))
    InventoryOrderDeduction.objects.update_or_create(
        restaurant=restaurant, order_source=source, order_id=order_id,
        defaults={'table_id': table.pk, 'table_name': table.table_name, 'table_number': table.table_number or '',
                  'status': 'unresolved' if counts['unresolved'] else 'deducted', 'deducted_items': counts['deducted'],
                  'unresolved_items': counts['unresolved'], 'exceeded': scope.filter(details__exceeded=True).exists()},
    )
    return list(materials.values())


DISH_MOVEMENTS = {
    'staff_meal': (Type.WASTE, 'Staff meal'), 'dropped': (Type.WASTE, 'Dropped or wrong dish'),
    'refire': (Type.REFIRE, 'Refire'), 'comp': (Type.COMP, 'Complimentary'),
}


@transaction.atomic
def record_dish(restaurant, item, quantity, kind, actor, *, request_id=None, chosen=None, reason='', note=''):
    """Deduct a dish that was cooked but is not on a paid order."""
    lock_stock(restaurant)
    request_id = str(request_id or uuid4())
    repeat = InventoryDeduction.objects.filter(restaurant=restaurant, order_source='dish', order_id=request_id).first()
    if repeat:
        return repeat
    snapshot = snapshots_for(restaurant, {item.pk: item}).get(item.pk)
    if not snapshot or snapshot['notTracked']:
        raise ValidationError('This dish is not tracked.')
    materials = lock_materials(restaurant, material_keys(snapshot))
    portions, details = plan_deduction(snapshot, quantity, materials, chosen)
    if not portions:
        raise ValidationError('Complete the recipe of this dish before recording it.')
    movement_type, default_reason = DISH_MOVEMENTS[kind]
    reason = reason or default_reason
    details.update(options=chosen or {}, reason=reason, recipeId=snapshot['recipeId'], recipeName=snapshot['recipeName'])
    entry = InventoryDeduction.objects.create(
        restaurant=restaurant, order_source='dish', order_id=request_id, order_item_id=uuid4().int >> 66, menu_item_id=item.pk,
        item_name=item.item_name, status='deducted', movement_type=movement_type, quantity=quantity, details=details,
    )
    deduct_entry(entry, portions, details, materials, movement_type, reason, actor, timezone.now(), note)
    return entry


@transaction.atomic
def prepare_batch(recipe, quantity, actor, note=''):
    """Turn raw materials into a prepared material, such as a sauce or dough."""
    restaurant = recipe.restaurant
    lock_stock(restaurant)
    lines = list(recipe.ingredients.select_related('material'))
    if not lines or any(not line.material_id for line in lines):
        raise ValidationError('Link every ingredient of this prep recipe before recording a batch.')
    output_id = str(recipe.output_material_id)
    materials = lock_materials(restaurant, {str(line.material_id) for line in lines} | {output_id})
    output = materials[output_id]
    share = quantity / recipe.output_quantity
    stamp, value = timezone.now(), ZERO
    for line in lines:
        material = materials[str(line.material_id)]
        used = stock_needed(line.quantity * share, line.unit, material.unit, material.yield_percent)
        value = value + used * material.unit_cost if value is not None and material.unit_cost is not None else None
        if used:
            consume(material, used, Type.USE, f'Prep: {recipe.name}'[:100], actor, stamp, note)
    receive(output, quantity, actor, stamp, kind=Type.USE, reason=f'Prepared: {recipe.name}'[:100], note=note,
            unit_cost=rounded(value / quantity) if value is not None else None)
    return list(materials.values())


def correct_deduction(entry, action, note, actor):
    """Apply the manager's choice after a refund or cancellation."""
    if entry.disposition:
        raise InventoryConflict('Stock for this item has already been reviewed.')
    lock_stock(entry.restaurant)
    used = list(entry.movements.filter(quantity_change__lt=0).select_related('batch').order_by('material_id', 'pk'))
    if not used:
        raise ValidationError('No linked stock was deducted for this item.')
    materials = lock_materials(entry.restaurant, {row.material_id for row in used})
    stamp = timezone.now()
    for row in used:
        material = materials[str(row.material_id)]
        quantity = -row.quantity_change
        if action != 'returned':
            # The stock already left at payment. This row only records why.
            movement(material, ZERO, Type.WASTE, 'Refunded after cooking', actor, stamp, note, row.batch, entry, quantity)
        elif row.batch_id:
            batch = InventoryBatch.objects.select_for_update().get(pk=row.batch_id)
            batch.quantity_remaining += max(ZERO, quantity + min(ZERO, material.stock_quantity))
            batch.save(update_fields=['quantity_remaining'])
            movement(material, quantity, Type.RESTORE, 'Returned from order', actor, stamp, note, batch, entry, quantity)
            material.save(update_fields=['stock_quantity'])
        else:
            receive(material, quantity, actor, stamp, kind=Type.RESTORE, reason='Returned from order', note=note, deduction=entry)
    entry.disposition = action
    entry.disposition_note = note
    entry.disposition_by = actor
    entry.disposition_at = stamp
    entry.save(update_fields=['disposition', 'disposition_note', 'disposition_by', 'disposition_at'])
    return list(materials.values())


def recipe_cost(ingredients):
    """Cost of (amount, unit, material) rows, or None while any cost is unknown."""
    total = ZERO
    for quantity, unit, material in ingredients:
        if material is None or quantity is None or material.unit_cost is None or material.archived_at:
            return None
        try:
            total += stock_needed(quantity, unit, material.unit, material.yield_percent) * material.unit_cost
        except (KeyError, ValueError):
            return None
    return total


def active_recipe_items(restaurant):
    """Menu item ids that have a usable recipe."""
    linked = InventoryRecipe.objects.filter(restaurant=restaurant, active=True, item__isnull=False)
    broken = linked.filter(ingredients__material__isnull=True).values('pk')
    ready = set(linked.exclude(pk__in=broken).filter(ingredients__isnull=False).values_list('item_id', flat=True))
    legacy = InventoryRecipeLine.objects.filter(item__restaurant=restaurant, material__isnull=False)
    return ready | set(legacy.exclude(item_id__in=linked.values('item_id')).values_list('item_id', flat=True))
