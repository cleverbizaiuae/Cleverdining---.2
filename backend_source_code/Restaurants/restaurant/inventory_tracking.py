"""Go-live, deduction on payment, unpaid orders, alerts, accuracy and the nightly check."""
import logging
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from item.models import Item
from .inventory_access import (
    Tracking, config_for, day_start, module_active, open_pause, plan_includes, settings_for, sync_tracking, tracked_at,
    trial_active, zone_for,
)
from .inventory_models import (
    InventoryAlertState, InventoryBatch, InventoryCount, InventoryDeduction, InventoryMaterial, InventoryMovement,
    InventoryOrderDeduction, InventoryRecipe, InventoryReconciliation, InventoryUntrackedItem,
)
from .inventory_stock import (
    CENT, ZERO, InventoryConflict, Type, active_recipe_items, consume, deduct_order, lock_materials, lock_stock,
    material_keys, order_lines, plan_deduction, receive,
)

logger = logging.getLogger(__name__)
COVERAGE_TARGET = 95
COVERAGE_DAYS = 30


# Payment ------------------------------------------------------------------

def mark_paid(order, source, actor=None):
    """Called whenever an order is saved as fully paid. Never raises.

    Only the first save that sees the order as paid gets past the conditional
    update, so retries and refreshes stop here.
    """
    if order.paid_at:
        return
    now = timezone.now()
    if type(order).objects.filter(pk=order.pk, paid_at__isnull=True).update(paid_at=now):
        order.paid_at = now
        settle(order, source, actor)


def settle(order, source, actor=None):
    try:
        with transaction.atomic():
            deduct_paid(order, source, actor)
    except Exception:
        # A stock problem must never stop a payment. Try once more when the payment has
        # been saved. The daily check picks up anything that still fails.
        logger.exception('Stock deduction failed for %s order %s', source, order.pk)
        transaction.on_commit(lambda: retry(order, source, actor), robust=True)


def retry(order, source, actor):
    with transaction.atomic():
        deduct_paid(order, source, actor)


def deduct_paid(order, source, actor=None):
    restaurant = order.restaurant
    policy = sync_tracking(restaurant)
    if policy.tracking_status != Tracking.ACTIVE or not tracked_at(restaurant, policy, order.paid_at):
        return False
    materials = deduct_order(order, source, actor)
    after_change(restaurant, materials)
    return True


def settle_free_tickets(session, actor):
    """Tickets with nothing to pay are settled when their table closes."""
    for ticket in session.tickets.filter(total=0, paid_at__isnull=True).exclude(status='cancelled').select_related('restaurant'):
        mark_paid(ticket, 'staff', actor)


# Unpaid orders ------------------------------------------------------------

def unpaid_orders(restaurant, policy=None):
    """Orders since go-live that were neither paid nor decided by a manager."""
    from order.models import Order
    from order.service_models import ServiceTicket
    policy = policy or settings_for(restaurant)
    if policy.tracking_status != Tracking.ACTIVE:
        return []
    handled = defaultdict(set)
    for source, key in InventoryOrderDeduction.objects.filter(
        restaurant=restaurant, created_at__gte=policy.tracking_started_at,
    ).values_list('order_source', 'order_id'):
        handled[source].add(key)
    tickets = ServiceTicket.objects.filter(
        restaurant=restaurant, paid_at__isnull=True, created_at__gte=policy.tracking_started_at, sent_at__isnull=False,
    ).exclude(status='cancelled').select_related('session__table').prefetch_related('lines')
    # Closing a guest session cancels its unpaid orders, even when the kitchen had started on them.
    abandoned = Q(status='cancelled', payment_status='cancelled') & ~Q(station_tickets__isnull=True) & Q(
        station_tickets__status__in=['preparing', 'ready'])
    orders = Order.objects.filter(
        restaurant=restaurant, paid_at__isnull=True, created_time__gte=policy.tracking_started_at,
    ).filter(~Q(status__in=['cancelled', 'awaiting_payment']) | abandoned).exclude(payment_status='paid').distinct().select_related(
        'device').prefetch_related('order_items__item')
    rows = [('staff', ticket, ticket.session.closed_at is None) for ticket in tickets if str(ticket.pk) not in handled['staff']]
    rows += [('qr', order, order.status not in ('cancelled', 'delivered', 'completed'))
             for order in orders if str(order.pk) not in handled['qr']]
    return rows


def unpaid_data(row):
    source, order, live = row
    staff = source == 'staff'
    table = order.session.table if staff else order.device
    lines = order.lines.all() if staff else order.order_items.all()
    return {'source': source, 'orderId': str(order.pk), 'table': table.table_name, 'station': order.station_label if staff else '',
            'status': order.status, 'live': live, 'createdAt': order.created_at if staff else order.created_time,
            'total': str(order.total if staff else order.total_price), 'paid': str(order.paid_amount if staff else order.amount_paid),
            'items': [{'name': line.item_name if staff else (line.item_name_snapshot or line.item.item_name),
                       'quantity': line.quantity} for line in lines]}


def reserved_stock(restaurant, policy=None, rows=None):
    """Stock promised to open, unpaid orders. This is a warning, not a deduction."""
    rows = [row for row in (unpaid_orders(restaurant, policy) if rows is None else rows) if row[2]]
    lines = [line for source, order, _ in rows for line in (order.lines.all() if source == 'staff' else order.order_items.all())
             if line.recipe_snapshot]
    keys = {key for line in lines for key in material_keys(line.recipe_snapshot)}
    if not keys:
        return {}
    materials = {str(row.pk): row for row in InventoryMaterial.objects.filter(pk__in=keys, restaurant=restaurant)}
    totals = defaultdict(Decimal)
    for line in lines:
        if isinstance(line.recipe_snapshot, dict) and line.recipe_snapshot.get('notTracked'):
            continue
        portions, _ = plan_deduction(line.recipe_snapshot, line.quantity, materials, getattr(line, 'selected_options', None))
        for key, quantity in portions.items():
            totals[materials[key].pk] += quantity
    return dict(totals)


@transaction.atomic
def resolve_unpaid(restaurant, source, order_id, choice, actor, note=''):
    """The manager says whether an unpaid order was served or never cooked."""
    from order.models import Order
    from order.service_models import ServiceTicket
    from order.service_orders import audit
    from order.views import _cancel_pending_payments
    staff = source == 'staff'
    model = ServiceTicket if staff else Order
    try:
        order = model.objects.select_for_update(of=('self',)).select_related('restaurant').get(pk=order_id, restaurant=restaurant)
    except (model.DoesNotExist, ValueError, TypeError, ValidationError):
        raise NotFound('This order is unavailable.')
    policy = lock_stock(restaurant)
    if policy.tracking_status != Tracking.ACTIVE:
        raise InventoryConflict('Stock tracking is not running.')
    if order.paid_at or InventoryOrderDeduction.objects.filter(
        restaurant=restaurant, order_source=source, order_id=str(order.pk),
    ).exists():
        raise InventoryConflict('This order has already been paid or reviewed.')
    paid = order.paid_amount if staff else order.amount_paid
    if choice == 'never_cooked' and paid:
        raise InventoryConflict('Refund the part payment before marking this order as never cooked.')
    materials = deduct_order(order, source, actor, write_off=True, note=note) if choice == 'served' else []
    table = order.session.table if staff else order.device
    InventoryOrderDeduction.objects.update_or_create(
        restaurant=restaurant, order_source=source, order_id=str(order.pk),
        defaults={'resolution': choice, 'resolution_note': note, 'resolved_by': actor, 'table_id': table.pk,
                  'table_name': table.table_name, 'table_number': table.table_number or '',
                  **({'status': 'ignored'} if choice == 'never_cooked' else {})},
    )
    # The order is over. It keeps any part payment, and otherwise closes without a sale.
    if staff:
        if order.status not in ('delivered', 'cancelled') or not paid:
            order.status = 'delivered' if paid else 'cancelled'
            order.save(update_fields=['status', 'updated_at'])
        audit(order, actor, 'order.written_off' if choice == 'served' else 'order.never_cooked', note=note)
    elif order.status != 'cancelled':
        order.status = 'delivered' if paid else 'cancelled'
        _cancel_pending_payments(order)
        order.save(update_fields=['status', 'payment_status', 'updated_time'])
    after_change(restaurant, materials)


# Go-live ------------------------------------------------------------------

def sellable_items(restaurant):
    return Item.objects.filter(restaurant=restaurant, availability=True)


def readiness(restaurant, policy=None):
    """What is left to do before tracking can start or resume."""
    policy = policy or settings_for(restaurant)
    materials = InventoryMaterial.objects.filter(restaurant=restaurant, archived_at__isnull=True)
    pause = open_pause(restaurant) if policy.tracking_status == Tracking.PAUSED else None
    counted = materials.filter(last_counted_at__isnull=False)
    if pause:
        counted = materials.filter(pk__in=InventoryCount.objects.filter(
            material__restaurant=restaurant, created_at__gt=pause.paused_at).values('material_id'))
    ready = active_recipe_items(restaurant)
    untracked = set(InventoryUntrackedItem.objects.filter(item__restaurant=restaurant).values_list('item_id', flat=True))
    items = list(sellable_items(restaurant).order_by('item_name').values('pk', 'item_name', 'is_alcoholic', 'station_id'))
    doubles = set(InventoryRecipe.objects.filter(
        restaurant=restaurant, options__option='serve', options__value='double').values_list('item_id', flat=True))
    unlinked = [{'id': row['pk'], 'name': row['item_name']} for row in items if row['pk'] not in ready and row['pk'] not in untracked]
    return {
        'materials': materials.count(),
        'uncounted': [{'id': row.pk, 'name': row.name} for row in materials.exclude(pk__in=counted.values('pk')).order_by('name')],
        'items': len(items), 'untracked': len(untracked), 'unlinkedItems': unlinked,
        'missingDoubles': [{'id': row['pk'], 'name': row['item_name']} for row in items if row['is_alcoholic'] and
                           row['station_id'] == Item.Station.BAR and row['pk'] in ready and row['pk'] not in doubles],
        'missingCosts': materials.filter(unit_cost__isnull=True).count(),
    }


def tracking_data(restaurant, policy, with_readiness=False):
    pause = open_pause(restaurant) if policy.tracking_status == Tracking.PAUSED else None
    # Only shown while a trial is what gives the restaurant the module.
    trial = policy.trial_ends_on if trial_active(restaurant) and not plan_includes(restaurant) else None
    data = {'trialEndsOn': trial, 'status': policy.tracking_status, 'startedAt': policy.tracking_started_at,
            'pausedAt': pause.paused_at if pause else None, 'pauseReason': pause.reason if pause else ''}
    if with_readiness:
        data['readiness'] = readiness(restaurant, policy) if policy.tracking_status != Tracking.ACTIVE else None
        data['pauses'] = [{'from': row.paused_at, 'to': row.resumed_at, 'reason': row.reason}
                          for row in restaurant.inventory_pauses.all()[:20]]
    return data


@transaction.atomic
def start_tracking(restaurant, actor, confirm=False):
    from .models import AdministrationEvent
    policy = lock_stock(restaurant)
    if policy.tracking_status == Tracking.ACTIVE:
        raise InventoryConflict('Stock tracking is already running.')
    state = readiness(restaurant, policy)
    if not state['materials']:
        raise ValidationError('Add your materials before starting stock tracking.')
    if state['uncounted']:
        raise ValidationError(f"Count every material first. {len(state['uncounted'])} still need a count.")
    if state['unlinkedItems'] and not confirm:
        raise ValidationError(f"{len(state['unlinkedItems'])} menu items have no recipe and are not marked as not tracked.")
    now, before = timezone.now(), policy.tracking_status
    pause = open_pause(restaurant)
    if pause:
        pause.resumed_at = now
        pause.save(update_fields=['resumed_at'])
    policy.tracking_started_at = policy.tracking_started_at or now
    policy.tracking_status = Tracking.ACTIVE
    policy.save(update_fields=['tracking_status', 'tracking_started_at', 'updated_at'])
    AdministrationEvent.objects.create(
        actor=actor, restaurant=restaurant, action='Stock tracking resumed' if pause else 'Stock tracking started',
        before={'tracking': before}, after={'tracking': policy.tracking_status, 'at': now.isoformat()},
    )
    return policy


# Counts -------------------------------------------------------------------

def record_count(restaurant, material_id, counted, actor, stamp, reason, note=''):
    policy = lock_stock(restaurant)
    material = lock_materials(restaurant, [material_id])[str(material_id)]
    kind = {Tracking.NOT_STARTED: InventoryCount.Kind.OPENING, Tracking.PAUSED: InventoryCount.Kind.RESUME}.get(
        policy.tracking_status, InventoryCount.Kind.REGULAR)
    if kind == InventoryCount.Kind.REGULAR and not material.last_counted_at:
        kind = InventoryCount.Kind.OPENING
    expected = material.stock_quantity
    difference = counted - expected
    percent = abs(difference) * 100 / abs(expected) if expected else (Decimal(100) if difference else ZERO)
    percent = min(percent, Decimal('9999999')).quantize(CENT)
    movement_type = Type.OPENING if kind == InventoryCount.Kind.OPENING else Type.COUNT
    if difference > ZERO:
        receive(material, difference, actor, stamp, kind=movement_type, reason=reason, note=note)
    elif difference < ZERO:
        consume(material, -difference, movement_type, reason, actor, stamp, note)
    count = InventoryCount.objects.create(
        material=material, kind=kind, expected=expected, counted=counted, variance=difference, variance_percent=percent,
        # Only a count against tracked stock says anything about accuracy.
        high=kind == InventoryCount.Kind.REGULAR and percent > Decimal(str(config_for(restaurant)['varianceThreshold'])),
        actor=actor, note=note,
    )
    material.last_counted_at = count.created_at
    material.save(update_fields=['last_counted_at'])
    after_change(restaurant, [material])
    return material, count


def count_due(material, restaurant):
    if not material.last_counted_at:
        return True
    age = (restaurant.service_date() - timezone.localdate(material.last_counted_at, timezone=zone_for(restaurant))).days
    return age >= (1 if material.count_frequency == 'daily' else 7)


def latest_counts(materials):
    latest = {}
    for count in InventoryCount.objects.filter(material__in=materials).order_by('created_at', 'pk'):
        latest[count.material_id] = count
    return latest


def accuracy_status(material, count, restaurant):
    if material.stock_quantity < 0 or (count and count.high):
        return 'unreliable'
    return 'needs_count' if count_due(material, restaurant) else 'good'


def coverage(restaurant, since):
    """How many paid items had a usable recipe."""
    rows = InventoryDeduction.objects.filter(restaurant=restaurant, created_at__gte=since, order_source__in=['staff', 'qr'])
    sold = rows.aggregate(deducted=Sum('quantity', filter=Q(status='deducted')), missing=Sum('quantity', filter=Q(status='needs_recipe')))
    deducted, missing = sold['deducted'] or 0, sold['missing'] or 0
    total = deducted + missing
    return {'percent': round(deducted * 100 / total, 1) if total else None, 'sold': total, 'missing': missing}


def accuracy_data(restaurant, materials):
    counts = latest_counts(materials)
    states = [accuracy_status(row, counts.get(row.pk), restaurant) for row in materials]
    cover = coverage(restaurant, timezone.now() - timedelta(days=COVERAGE_DAYS))
    stamps = [row.last_counted_at for row in materials]
    warnings = []
    if cover['percent'] is not None and cover['percent'] < COVERAGE_TARGET:
        warnings.append(f"Only {cover['percent']}% of paid items had a recipe in the last {COVERAGE_DAYS} days.")
    if states.count('unreliable'):
        warnings.append(f"Materials with unreliable stock: {states.count('unreliable')}.")
    if states.count('needs_count'):
        warnings.append(f"Materials due a count: {states.count('needs_count')}.")
    return {'coverage': cover, 'target': COVERAGE_TARGET, 'good': states.count('good'), 'needsCount': states.count('needs_count'),
            'unreliable': states.count('unreliable'), 'lastFullCount': min(stamps) if stamps and all(stamps) else None,
            'warnings': warnings}


# Alerts -------------------------------------------------------------------

def set_alert_state(restaurant, key, value):
    """Remember when an alert started, so it is raised once and clears itself."""
    now = timezone.now()
    row, created = InventoryAlertState.objects.get_or_create(
        restaurant=restaurant, key=key, defaults={'state': value, 'since': now if value != 'normal' else None},
    )
    if created or row.state == value:
        return row.since
    # Use a conditional update so parallel evaluators cannot replace an established timestamp.
    stamp = now if value != 'normal' else None
    changed = InventoryAlertState.objects.filter(pk=row.pk, state=row.state).update(state=value, since=stamp)
    return stamp if changed else InventoryAlertState.objects.get(pk=row.pk).since


def missing_recipes(restaurant, policy):
    """Tracked dishes sold recently that still have no usable recipe."""
    rows = InventoryDeduction.objects.filter(
        restaurant=restaurant, status='needs_recipe', created_at__gte=max(
            policy.tracking_started_at, timezone.now() - timedelta(days=COVERAGE_DAYS)),
    ).order_by('created_at', 'pk')
    ready = active_recipe_items(restaurant)
    untracked = set(InventoryUntrackedItem.objects.filter(item__restaurant=restaurant).values_list('item_id', flat=True))
    dishes = {}
    for row in rows:
        if row.menu_item_id in ready or row.menu_item_id in untracked:
            continue
        dish = dishes.setdefault(row.menu_item_id or row.item_name, {
            'menuItemId': row.menu_item_id, 'item': row.item_name, 'sold': 0, 'since': row.created_at,
            'missingIngredients': row.details.get('missingIngredients', []), 'reason': row.details.get('reason', '')})
        dish['sold'] += row.quantity
    return list(dishes.values())


def out_of_stock_dishes(restaurant, materials):
    """Optionally sell out dishes whose material ran out, and bring them back on restock."""
    today = restaurant.service_date()
    empty = set(InventoryMaterial.objects.filter(restaurant=restaurant, stock_quantity__lte=0).values_list('pk', flat=True))
    recipes = InventoryRecipe.objects.filter(
        restaurant=restaurant, active=True, item__isnull=False, ingredients__material__in=[row.pk for row in materials],
    ).distinct().select_related('item').prefetch_related('ingredients')
    for recipe in recipes:
        item, key = recipe.item, f'soldout:{recipe.item_id}'
        blocked = any(line.material_id in empty for line in recipe.ingredients.all())
        if blocked and item.sold_out_on != today:
            Item.objects.filter(pk=item.pk).update(sold_out_on=today)
            InventoryAlertState.objects.update_or_create(
                restaurant=restaurant, key=key, defaults={'state': 'hidden', 'since': timezone.now()})
        elif not blocked and InventoryAlertState.objects.filter(restaurant=restaurant, key=key, state='hidden').update(
            state='normal', since=None,
        ):
            Item.objects.filter(pk=item.pk).update(sold_out_on=None)


def after_change(restaurant, materials):
    if materials and config_for(restaurant)['hideOutOfStock']:
        out_of_stock_dishes(restaurant, materials)


# Nightly check ------------------------------------------------------------

def missed_orders(restaurant, policy):
    """Paid orders with at least one line that never reached the stock ledger."""
    from order.models import Order
    from order.service_models import ServiceTicket
    found = []
    for source, queryset in (
        ('staff', ServiceTicket.objects.exclude(status='cancelled').filter(paid_amount__gte=F('total')).prefetch_related('lines')),
        ('qr', Order.objects.exclude(status='cancelled').filter(payment_status='paid').prefetch_related('order_items__item')),
    ):
        done = set(InventoryDeduction.objects.filter(restaurant=restaurant, order_source=source).values_list('order_item_id', flat=True))
        for order in queryset.filter(restaurant=restaurant, paid_at__gte=policy.tracking_started_at):
            if any(line.pk not in done for line in order_lines(order, source)) and tracked_at(restaurant, policy, order.paid_at):
                found.append((order, source))
    return found


def reconcile(restaurant):
    """Recompute every material from its movements and recover missed orders."""
    policy = sync_tracking(restaurant)
    recovered = 0
    if policy.tracking_status == Tracking.ACTIVE:
        for order, source in missed_orders(restaurant, policy):
            try:
                with transaction.atomic():
                    deduct_paid(order, source)
                recovered += 1
            except Exception:
                logger.exception('Daily check could not deduct %s order %s', source, order.pk)
    with transaction.atomic():
        lock_stock(restaurant)
        moved = dict(InventoryMovement.objects.filter(material__restaurant=restaurant).values_list('material_id').annotate(Sum('quantity_change')))
        shelved = dict(InventoryBatch.objects.filter(material__restaurant=restaurant).values_list('material_id').annotate(Sum('quantity_remaining')))
        materials = list(InventoryMaterial.objects.filter(restaurant=restaurant))
        mismatches = [
            {'materialId': str(row.pk), 'material': row.name, 'stored': str(row.stock_quantity),
             'expected': str(moved.get(row.pk, ZERO)), 'batches': str(shelved.get(row.pk, ZERO))}
            for row in materials
            if moved.get(row.pk, ZERO) != row.stock_quantity or shelved.get(row.pk, ZERO) != max(ZERO, row.stock_quantity)
        ]
        result = InventoryReconciliation.objects.create(
            restaurant=restaurant, materials_checked=len(materials), mismatches=mismatches, recovered_orders=recovered)
    if policy.tracking_status == Tracking.ACTIVE:
        after_change(restaurant, materials)
    if mismatches:
        report_mismatch(restaurant, result)
    return result


def report_mismatch(restaurant, result):
    from .models import AdministrationEvent
    names = ', '.join(row['material'] for row in result.mismatches)
    logger.error('Stock mismatch at restaurant %s: %s', restaurant.pk, result.mismatches)
    AdministrationEvent.objects.create(restaurant=restaurant, action=f'Stock check found {len(result.mismatches)} mismatches',
                                       after={'mismatches': result.mismatches})
    if settings.INVENTORY_ALERT_EMAILS:
        send_mail(f'Stock mismatch at {restaurant.resturent_name}',
                  f'The daily stock check found stored stock that does not match its history: {names}.',
                  settings.DEFAULT_FROM_EMAIL, settings.INVENTORY_ALERT_EMAILS, fail_silently=True)


def reconcile_if_due(restaurant):
    """Run the daily check on the first visit of the day when no scheduler has run it."""
    today = day_start(restaurant, restaurant.service_date())
    if not InventoryReconciliation.objects.filter(restaurant=restaurant, ran_at__gte=today).exists():
        reconcile(restaurant)


# Summaries ----------------------------------------------------------------

def stock_summary(restaurant, since, until=None):
    until = until or timezone.now()
    sold = InventoryDeduction.objects.filter(
        restaurant=restaurant, created_at__gte=since, created_at__lte=until, order_source__in=['staff', 'qr'], movement_type=Type.SALE,
    ).aggregate(total=Sum('quantity'), missing=Sum('quantity', filter=Q(status='needs_recipe')))
    moves = InventoryMovement.objects.filter(material__restaurant=restaurant, recorded_at__gte=since, recorded_at__lte=until)
    cost = {row['movement_type']: row['total'] for row in moves.filter(quantity_change__lte=0).values('movement_type').annotate(total=Sum('total_cost'))}
    counts = InventoryCount.objects.filter(material__restaurant=restaurant, kind='regular', created_at__gte=since, created_at__lte=until)
    variance = moves.filter(movement_type=Type.COUNT)
    lost = variance.filter(quantity_change__lt=0).aggregate(total=Sum('total_cost'))['total'] or ZERO
    gained = variance.filter(quantity_change__gt=0).aggregate(total=Sum('total_cost'))['total'] or ZERO
    return {'unitsSold': sold['total'] or 0, 'soldWithoutRecipe': sold['missing'] or 0,
            'costOfSales': str(cost.get(Type.SALE) or ZERO), 'wasteCost': str(cost.get(Type.WASTE) or ZERO),
            'writeOffCost': str(cost.get(Type.WRITE_OFF) or ZERO), 'counts': counts.count(),
            'highVariance': counts.filter(high=True).count(), 'varianceCost': str(gained - lost)}


def health(restaurant):
    """One row of the Super Admin inventory health panel."""
    policy = sync_tracking(restaurant)
    materials = list(InventoryMaterial.objects.filter(restaurant=restaurant, archived_at__isnull=True))
    accuracy = accuracy_data(restaurant, materials)
    week = coverage(restaurant, timezone.now() - timedelta(days=7))
    last = InventoryReconciliation.objects.filter(restaurant=restaurant).first()
    return {'id': restaurant.pk, 'name': restaurant.resturent_name, 'active': module_active(restaurant),
            **{key: value for key, value in tracking_data(restaurant, policy).items()},
            'materials': len(materials), 'lastFullCount': accuracy['lastFullCount'], 'coverage': accuracy['coverage']['percent'],
            'soldWithoutRecipe': week['missing'], 'negative': [row.name for row in materials if row.stock_quantity < 0],
            'unreliable': accuracy['unreliable'],
            'lastCheck': {'at': last.ran_at, 'mismatches': last.mismatches, 'recovered': last.recovered_orders} if last else None}
