"""Acceptance tests of the Inventory and Recipes spec, section 9. Numbers match the spec."""
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from category.models import Category
from device.models import Device, GuestSession
from item.models import Item
from order.models import Order, OrderItem
from order.service_models import ServiceTableSession, ServiceTicket, ServiceTicketLine
from payment.models import Payment
from .inventory_access import module_active, settings_for
from .inventory_models import (
    InventoryCategory, InventoryCount, InventoryDeduction, InventoryMaterial, InventoryMovement, InventoryRecipe,
    InventoryRecipeLine, InventoryRecipeOption, InventoryReconciliation, InventoryTrackingPause,
)
from .inventory_stock import correct_deduction, receive, snapshots_for
from .inventory_tracking import reconcile, reserved_stock
from .models import AdministrationEvent, BusinessDay, OperationsLicence, OperationsPackage, Restaurant

D = Decimal


class Fixture:
    def build(self):
        for key in ('Starter', 'Growth'):
            OperationsPackage.objects.update_or_create(key=key, defaults={
                'name': key, 'description': key, 'prices': {}, 'includes_inventory': key == 'Growth'})
        self.users = {role: User.objects.create_user(username=f'{role}-acc', email=f'{role}@accuracy.test', role=role)
                      for role in ('owner', 'manager', 'chef', 'bartender', 'staff', 'cashier')}
        self.admin = User.objects.create_user(username='super', email='super@accuracy.test', role='admin', is_superuser=True, is_staff=True)
        self.place = Restaurant.objects.create(owner=self.users['owner'], resturent_name='Accuracy', phone_number='+971500000901', has_bar=True)
        today = self.place.service_date()
        OperationsLicence.objects.create(restaurant=self.place, package_id='Growth', start=today - timedelta(days=30),
                                         end=today + timedelta(days=300), term=12)
        for role in ('manager', 'chef', 'bartender', 'staff', 'cashier'):
            ChefStaff.objects.create(restaurant=self.place, user=self.users[role], action='active')
        with patch.object(Device, 'generate_qr_code'):
            self.tables = [Device.objects.create(restaurant=self.place, user=self.users['owner'], table_name=f'Table {n}', table_number=str(n))
                           for n in range(1, 4)]
        food = Category.objects.create(restaurant=self.place, Category_name='Mains')
        drinks = Category.objects.create(restaurant=self.place, Category_name='Spirits', menu_section='bar')
        self.dish = Item.objects.create(restaurant=self.place, category=food, item_name='Fish and rice', price=40)
        self.gin = Item.objects.create(restaurant=self.place, category=drinks, item_name='Gin', price=30, station_id='bar',
                                       is_alcoholic=True, double_upgrade_price=20)
        self.water = Item.objects.create(restaurant=self.place, category=food, item_name='Bottled water', price=5)
        self.group = InventoryCategory.objects.create(restaurant=self.place, name='Stock')
        self.fish = self.material('Fish', 'g', 10000, yield_percent=80)
        self.rice = self.material('Rice', 'kg', 20)
        self.oil = self.material('Oil', 'ml', 5000)
        self.spirit = self.material('Gin bottle', 'ml', 7000, station='bar')
        self.recipe(self.dish, [(self.fish, 200, 'g'), (self.rice, 125, 'g'), (self.oil, 15, 'ml')])
        pour = self.recipe(self.gin, [(self.spirit, 30, 'ml')])
        InventoryRecipeOption.objects.create(recipe=pour, option='serve', value='double', material=self.spirit, quantity=30, unit='ml')

    def material(self, name, unit, opening, expiry=None, **extra):
        row = InventoryMaterial.objects.create(restaurant=self.place, category=self.group, name=name, unit=unit, **extra)
        if opening:
            receive(row, D(opening), self.users['owner'], timezone.now(), kind='opening-count', reason='Opening count', unit_cost=D('0.02'), expiry_date=expiry)
        InventoryCount.objects.create(material=row, kind='opening', expected=opening, counted=opening, variance=0, variance_percent=0)
        row.last_counted_at = timezone.now()
        row.save()
        return row

    def recipe(self, item, lines):
        recipe = InventoryRecipe.objects.create(restaurant=self.place, item=item, name=item.item_name, category='Mains',
                                                portion_size='1', image='/media/x.png', steps=['Cook'])
        InventoryRecipeLine.objects.bulk_create([
            InventoryRecipeLine(recipe=recipe, material=row, name=row.name, quantity=amount, unit=unit) for row, amount, unit in lines])
        return recipe

    def api(self, role='manager'):
        client = APIClient()
        client.force_authenticate(self.admin if role == 'admin' else self.users[role])
        return client

    def url(self, route):
        return f'/api/staff/inventory/{route}/?restaurantId={self.place.pk}'

    def ok(self, response, code=200):
        self.assertEqual(response.status_code, code, getattr(response, 'data', ''))
        return response.json() if response.content else None

    def start(self):
        return self.ok(self.api().post(self.url('start-tracking'), {'confirmIncomplete': True}, format='json'))

    def left(self, material):
        return InventoryMaterial.objects.get(pk=material.pk).stock_quantity

    def send(self, items, table=0, session=None, station='kitchen', role='manager', **line):
        payload = {'restaurantId': self.place.pk, 'tableId': self.tables[table].pk, 'stationId': station, 'requestId': str(uuid4()),
                   'sessionId': session, 'guestCount': 2, 'items': [
                       {'foodItemId': item.pk, 'quantity': count, 'selectedOptions': options, **line} for item, count, options in items]}
        return self.ok(self.api(role).post('/api/staff/orders', payload, format='json'))

    def pay(self, ticket_id):
        total = ServiceTicket.objects.get(pk=ticket_id).total
        return self.api().post(f'/api/staff/orders/{ticket_id}/cash/', {'amount': str(total)}, format='json')

    def qr_order(self, items, table=1):
        guest = GuestSession.objects.create(device=self.tables[table], session_token=uuid4().hex, is_private=True)
        created = self.ok(APIClient().post('/api/customer/orders/', {
            'request_id': str(uuid4()), 'payment_method': 'cash',
            'order_items': [{'item': item.pk, 'quantity': count} for item, count in items],
        }, format='json', HTTP_X_GUEST_SESSION_TOKEN=guest.session_token), 201)
        return Order.objects.get(pk=created['id'])

    def confirm(self, order):
        return self.api('owner').patch(f'/owners/orders/confirm-cash/{order.pk}/', {}, format='json')

    def licence(self, **changes):
        today = self.place.service_date()
        data = dict(package='Growth', start=str(today - timedelta(days=30)), end=str(today + timedelta(days=300)), term=12, due=None,
                    amount='0', frequency='monthly')
        return self.api('admin').put(f'/owners/administration/licences/{self.place.pk}/', {**data, **changes}, format='json')


class PlanGatingTests(Fixture, TestCase):
    def setUp(self):
        self.build()

    def test_01_plan_without_module_gets_403_everywhere(self):
        self.ok(self.licence(package='Starter'))
        for role in ('owner', 'manager', 'chef'):
            for route in ('overview', 'materials', 'settings', 'reports', 'alerts', 'setup', 'purchases'):
                response = self.api(role).get(self.url(route))
                self.assertEqual((response.status_code, response.json()['detail']), (403, 'Not included in your plan'), route)
            for route in ('/api/staff/recipes/', '/api/staff/recipes/menu-items/'):
                self.assertEqual(self.api(role).get(route).status_code, 403)
            feature = self.ok(self.api(role).get(self.url('feature')))
            self.assertFalse(feature['enabled'])
        for role in ('staff', 'cashier'):
            self.assertEqual(self.api(role).get(self.url('feature')).status_code, 403)

    def test_02_and_06_switch_follows_the_plan_and_changes_are_audited(self):
        refused = self.licence(package='Starter', inventory=True)
        self.assertEqual(refused.status_code, 400)
        self.assertIn('Not in this plan', str(refused.data))
        self.assertTrue(module_active(Restaurant.objects.get(pk=self.place.pk)))
        self.ok(self.licence(package='Growth', inventory=False))
        event = AdministrationEvent.objects.latest('pk')
        self.assertEqual((event.actor, event.before['inventory'], event.after['inventory']), (self.admin, True, False))
        self.ok(self.licence(package='Starter'))
        event = AdministrationEvent.objects.latest('pk')
        self.assertEqual((event.before['package'], event.after['package']), ('Growth', 'Starter'))
        self.assertFalse(settings_for(self.place).enabled)
        row = self.ok(self.api('admin').get('/owners/administration/'))['licences'][0]
        self.assertEqual((row['includesInventory'], row['inventory']), (False, False))
        self.ok(self.licence(package='Growth'))
        self.assertTrue(module_active(Restaurant.objects.get(pk=self.place.pk)))

    def test_03_and_17_nothing_deducts_before_start_tracking(self):
        early = self.send([(self.dish, 1, {})])
        self.ok(self.pay(early['orderId']))
        overview = self.ok(self.api().get(self.url('overview')))
        self.assertEqual((overview['tracking']['status'], overview['alerts']), ('not_started', []))
        self.assertEqual([row['name'] for row in overview['tracking']['readiness']['unlinkedItems']], ['Bottled water'])
        blocked = self.api().post(self.url('start-tracking'), {}, format='json')
        self.assertEqual(blocked.status_code, 400)
        self.ok(self.api().post(self.url('untracked-items'), {'itemIds': [self.water.pk], 'tracked': False}, format='json'))
        InventoryMaterial.objects.filter(pk=self.oil.pk).update(last_counted_at=None)
        self.assertIn('Count every material', str(self.api().post(self.url('start-tracking'), {}, format='json').data))
        self.ok(self.api().post(self.url(f'materials/{self.oil.pk}/count'), {'countedQuantity': '4000', 'reason': 'Opening count'}, format='json'))
        self.assertEqual(InventoryMovement.objects.filter(material=self.oil).latest('pk').movement_type, 'opening-count')
        open_order = self.send([(self.dish, 1, {})], table=1)
        self.assertEqual(self.api('chef').post(self.url('start-tracking'), {}, format='json').status_code, 403)
        self.ok(self.api().post(self.url('start-tracking'), {}, format='json'))
        self.assertEqual(self.left(self.fish), 10000)
        # Saving an order again that was paid before go-live is not a new payment.
        ServiceTicket.objects.get(pk=early['orderId']).save()
        self.assertEqual(reconcile(self.place).recovered_orders, 0)
        self.assertEqual(self.left(self.fish), 10000)
        self.ok(self.pay(open_order['orderId']))
        self.assertEqual(self.left(self.fish), 9750)

    def test_04_downgrade_and_expiry_pause_and_require_a_full_count(self):
        self.start()
        self.ok(self.licence(package='Starter'))
        pause = InventoryTrackingPause.objects.get()
        self.assertEqual(pause.reason, 'Not included in the plan')
        self.assertLess(timezone.now() - pause.paused_at, timedelta(seconds=30))
        while_off = self.send([(self.dish, 1, {})])
        self.ok(self.pay(while_off['orderId']))
        self.ok(self.licence(package='Growth'))
        overview = self.ok(self.api().get(self.url('overview')))
        self.assertEqual((overview['tracking']['status'], len(overview['tracking']['readiness']['uncounted']), overview['alerts']), ('paused', 4, []))
        self.assertEqual(self.api().post(self.url('start-tracking'), {'confirmIncomplete': True}, format='json').status_code, 400)
        for row in (self.fish, self.rice, self.oil, self.spirit):
            self.ok(self.api().post(self.url(f'materials/{row.pk}/count'), {'countedQuantity': '500', 'reason': 'Count after a pause'}, format='json'))
        self.start()
        pause.refresh_from_db()
        self.assertIsNotNone(pause.resumed_at)
        self.assertEqual(reconcile(self.place).recovered_orders, 0)
        self.assertEqual(self.left(self.fish), 500)
        # Expiry is noticed late, but the pause starts when the licence ended.
        ended = self.place.service_date() - timedelta(days=2)
        OperationsLicence.objects.filter(restaurant=self.place).update(end=ended)
        late = self.send([(self.dish, 1, {})], table=1)
        self.ok(self.pay(late['orderId']))
        self.assertEqual(self.left(self.fish), 500)
        pause = InventoryTrackingPause.objects.get(resumed_at__isnull=True)
        self.assertEqual((pause.reason, timezone.localdate(pause.paused_at, timezone=timezone.get_fixed_timezone(240))),
                         ('Licence not active', ended + timedelta(days=1)))
        self.assertEqual(InventoryMaterial.objects.count(), 4)

    def test_05_orders_work_the_same_with_the_module_off(self):
        self.ok(self.licence(package='Starter'))
        with patch('restaurant.inventory_tracking.logger.exception') as failure:
            ticket = self.send([(self.dish, 2, {})])
            self.assertIsNone(ServiceTicket.objects.get(pk=ticket['orderId']).lines.get().recipe_snapshot)
            self.ok(self.pay(ticket['orderId']))
            order = self.qr_order([(self.dish, 1)])
            self.ok(self.confirm(order))
        failure.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'paid')
        self.assertFalse(InventoryDeduction.objects.exists())


class DeductionTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        self.start()

    def test_07_exact_amounts_with_usable_yield(self):
        ticket = self.send([(self.dish, 1, {})])
        self.ok(self.pay(ticket['orderId']))
        # 200 g of usable fish at 80% yield takes 250 g from the shelf.
        self.assertEqual([self.left(row) for row in (self.fish, self.rice, self.oil)], [9750, D('19.875'), 4985])

    def test_08_and_10_two_stations_and_repeated_payment_deduct_once(self):
        food = self.send([(self.dish, 1, {})])
        drink = self.send([(self.gin, 1, {'serve': 'single'})], session=food['sessionId'], station='bar')
        for ticket in (food, drink, food, drink):
            self.ok(self.pay(ticket['orderId']))
        ServiceTicket.objects.get(pk=food['orderId']).save()
        self.assertEqual([self.left(self.fish), self.left(self.spirit)], [9750, 6970])
        order = self.qr_order([(self.dish, 1)])
        self.ok(self.confirm(order))
        self.confirm(order)
        self.assertEqual(self.left(self.fish), 9500)
        self.assertEqual(InventoryMovement.objects.filter(material=self.fish, movement_type='sale').latest('pk').payment_ref,
                         str(Payment.objects.get(order=order).pk))

    def test_09_split_payment_deducts_after_the_last_part(self):
        ticket = ServiceTicket.objects.get(pk=self.send([(self.dish, 1, {})])['orderId'])
        ticket.paid_amount = ticket.total / 2
        ticket.save(update_fields=['paid_amount'])
        self.assertEqual(self.left(self.fish), 10000)
        ticket.paid_amount = ticket.total
        ticket.save(update_fields=['paid_amount'])
        self.assertEqual(self.left(self.fish), 9750)

    def test_12_double_measure_deducts_the_extra_amount(self):
        ticket = self.send([(self.gin, 2, {'serve': 'double'})], station='bar')
        self.ok(self.pay(ticket['orderId']))
        self.assertEqual(self.left(self.spirit), 6880)

    def test_13_exceptions_have_the_right_type_and_reason(self):
        paid = self.send([(self.dish, 1, {})])
        self.send([(self.dish, 1, {})], session=paid['sessionId'], complimentaryReason='Service recovery')
        self.send([(self.dish, 1, {})], session=paid['sessionId'], complimentaryReason='Refire')
        self.ok(self.pay(paid['orderId']))
        ServiceTicket.objects.update(status='delivered')
        self.assertEqual(self.left(self.fish), 9750)
        self.ok(self.api().post(f'/api/staff/tables/{self.tables[0].pk}/close/', {}, format='json'))
        self.assertEqual(self.left(self.fish), 9250)
        request_id = str(uuid4())
        for _ in range(2):
            self.ok(self.api('chef').post(self.url('dish-use'), {'requestId': request_id, 'itemId': self.dish.pk, 'quantity': 1, 'kind': 'staff_meal'}, format='json'), 201)
        no_reason = self.api('chef').post(self.url('dish-use'), {'requestId': str(uuid4()), 'itemId': self.dish.pk, 'quantity': 1, 'kind': 'dropped'}, format='json')
        self.assertEqual(no_reason.status_code, 400)
        self.ok(self.api('chef').post(self.url('dish-use'), {'requestId': str(uuid4()), 'itemId': self.dish.pk, 'quantity': 1,
                                                             'kind': 'dropped', 'reason': 'Dropped plate'}, format='json'), 201)
        self.ok(self.api('chef').post(self.url('dish-use'), {'requestId': str(uuid4()), 'itemId': self.dish.pk, 'quantity': 1, 'kind': 'refire'}, format='json'), 201)
        moves = Counter(InventoryMovement.objects.filter(material=self.fish, quantity_change__lt=0).values_list('movement_type', 'reason'))
        self.assertEqual(moves, {('sale', 'Order paid'): 1, ('comp', 'Service recovery'): 1, ('refire', 'Refire'): 2,
                                 ('waste', 'Staff meal'): 1, ('waste', 'Dropped plate'): 1})

    def test_14_end_of_day_forces_a_choice(self):
        BusinessDay.objects.create(restaurant=self.place, is_active=True)
        served, never = self.send([(self.dish, 1, {})]), self.send([(self.dish, 2, {})], table=1)
        order = self.qr_order([(self.dish, 1)], table=2)
        self.assertEqual(reserved_stock(self.place)[self.fish.pk], 1000)
        blocked = self.api().post('/owners/business-days/close_day/')
        self.assertEqual((blocked.status_code, len(blocked.json()['unpaid_orders'])), (400, 3))
        for source, key, choice in (('staff', served['orderId'], 'served'), ('staff', never['orderId'], 'never_cooked'), ('qr', order.pk, 'served')):
            body = {'source': source, 'orderId': str(key), 'choice': choice}
            self.assertEqual(self.api('chef').post(self.url('unpaid-orders'), body, format='json').status_code, 403)
            self.ok(self.api().post(self.url('unpaid-orders'), body, format='json'))
            self.assertEqual(self.api().post(self.url('unpaid-orders'), body, format='json').status_code, 409)
        self.assertEqual(self.left(self.fish), 9500)
        self.assertEqual(set(InventoryMovement.objects.filter(quantity_change__lt=0).values_list('movement_type', flat=True)), {'write-off'})
        self.assertEqual(reserved_stock(self.place), {})
        GuestSession.objects.update(is_active=False)
        closed = self.ok(self.api().post('/owners/business-days/close_day/'))
        self.assertEqual((closed['summary']['stock']['unitsSold'], D(closed['summary']['stock']['writeOffCost'])), (0, D('10.60')))
        self.assertEqual(self.ok(self.api().get(self.url('served-item-dispositions'))), [])

    def test_walk_out_after_the_guest_session_is_closed_still_needs_a_choice(self):
        order = self.qr_order([(self.dish, 1)])
        order.station_tickets.update(status='preparing')
        Order.objects.filter(pk=order.pk).update(status='cancelled', payment_status='cancelled')
        overview = self.ok(self.api().get(self.url('overview')))
        self.assertEqual([row['orderId'] for row in overview['unpaidOrders']], [str(order.pk)])
        self.assertIn('unpaid_orders', [row['type'] for row in overview['alerts']])

    def test_15_refund_choices_give_the_right_stock(self):
        tickets = [self.send([(self.dish, 1, {})], table=n)['orderId'] for n in range(2)]
        for ticket in tickets:
            self.ok(self.pay(ticket))
        self.assertEqual(self.left(self.fish), 9500)
        self.assertEqual(self.ok(self.api().get(self.url('served-item-dispositions'))), [])
        ServiceTicket.objects.filter(pk__in=tickets).update(paid_amount=0)
        rows = self.ok(self.api().get(self.url('served-item-dispositions')))
        self.assertEqual(len(rows), 2)
        for row, choice in zip(rows, ('returned', 'recorded_as_waste')):
            self.ok(self.api().post(self.url(f"served-item-dispositions/{row['orderItemId']}"),
                                    {'source': 'staff', 'disposition': choice, 'note': 'Refunded'}, format='json'))
        self.assertEqual(self.left(self.fish), 9750)
        self.assertEqual(InventoryMovement.objects.filter(material=self.fish, movement_type='restore').get().quantity_change, 250)
        waste = self.ok(self.api().get(self.url('reports') + '&type=waste'))
        self.assertEqual({D(row['dispositionQuantity']) for row in waste if row['material'] == 'Fish'}, {D(250)})
        self.assertEqual(reconcile(self.place).mismatches, [])

    def test_18_earliest_expiry_goes_first(self):
        today = self.place.service_date()
        butter = self.material('Butter', 'g', 100, today + timedelta(days=20))
        receive(butter, D(100), None, timezone.now(), expiry_date=today + timedelta(days=5))
        self.ok(self.api().post(self.url('usage'), {'materialId': str(butter.pk), 'quantity': '120', 'reason': 'Kitchen use'}, format='json'))
        self.assertEqual({row.expiry_date: row.quantity_remaining for row in butter.batches.all()},
                         {today + timedelta(days=5): 0, today + timedelta(days=20): 80})

    def test_failed_deduction_never_blocks_payment_and_is_recovered(self):
        ticket = self.send([(self.dish, 1, {})])
        with patch('restaurant.inventory_tracking.deduct_order', side_effect=RuntimeError('stock service down')):
            self.ok(self.pay(ticket['orderId']))
        self.assertEqual(self.left(self.fish), 10000)
        result = reconcile(self.place)
        self.assertEqual((result.recovered_orders, result.mismatches, self.left(self.fish)), (1, [], 9750))
        self.assertEqual(reconcile(self.place).recovered_orders, 0)

    def test_untracked_item_and_part_paid_walk_out(self):
        self.ok(self.api().post(self.url('untracked-items'), {'itemIds': [self.water.pk], 'tracked': False}, format='json'))
        ticket = self.send([(self.water, 3, {})])
        self.ok(self.pay(ticket['orderId']))
        self.assertEqual(InventoryDeduction.objects.get().status, 'not_tracked')
        self.assertEqual(self.ok(self.api().get(self.url('overview')))['accuracy']['coverage']['sold'], 0)
        part = ServiceTicket.objects.get(pk=self.send([(self.dish, 1, {})], table=1)['orderId'])
        ServiceTicket.objects.filter(pk=part.pk).update(paid_amount=10)
        body = {'source': 'staff', 'orderId': str(part.pk), 'choice': 'never_cooked'}
        self.assertEqual(self.api().post(self.url('unpaid-orders'), body, format='json').status_code, 409)
        self.ok(self.api().post(self.url('unpaid-orders'), {**body, 'choice': 'served'}, format='json'))
        part.refresh_from_db()
        self.assertEqual((part.status, part.paid_amount, self.left(self.fish)), ('delivered', 10, 9750))

    def test_prep_batch_moves_raw_stock_into_a_prepared_material(self):
        sauce = self.material('Sauce', 'ml', 0)
        created = self.ok(self.api().post('/api/staff/recipes/', {
            'name': 'House sauce', 'category': 'Prep', 'portionSize': '1 batch', 'image': '/media/x.png', 'steps': ['Mix'],
            'outputMaterialId': str(sauce.pk), 'outputQuantity': '1000',
            'ingredients': [{'materialId': str(self.oil.pk), 'quantityPerPortion': '400', 'unit': 'ml'}]}, format='json'), 201)
        self.assertEqual(D(created['costPerUnit']), D('0.008'))
        self.ok(self.api('chef').post(self.url('prep'), {'recipeId': created['id'], 'quantity': '500'}, format='json'), 201)
        sauce.refresh_from_db()
        self.assertEqual((self.left(self.oil), sauce.stock_quantity, sauce.unit_cost), (4800, 500, D('0.008')))
        self.assertEqual(reconcile(self.place).mismatches, [])
        loop = self.api().patch(f"/api/staff/recipes/{created['id']}/", {
            'ingredients': [{'materialId': str(sauce.pk), 'quantityPerPortion': '1', 'unit': 'ml'}]}, format='json')
        self.assertEqual(loop.status_code, 400)

    def test_movements_cannot_be_edited_or_deleted(self):
        entry = InventoryMovement.objects.first()
        entry.quantity_change = 5
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()


class AlertTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        self.start()

    def alerts(self, role='manager'):
        return self.ok(self.api(role).get(self.url('alerts')))

    def test_21_low_stock_counts_reserved_orders_and_clears_on_restock(self):
        InventoryMaterial.objects.filter(pk=self.fish.pk).update(minimum_quantity=9750)
        self.assertEqual(self.alerts(), [])
        ticket = self.send([(self.dish, 1, {})])
        first = self.alerts()
        self.assertEqual([(row['type'], row['materialId'], D(row['reservedQuantity'])) for row in first], [('low_stock', str(self.fish.pk), 250)])
        self.ok(self.pay(ticket['orderId']))
        again = self.alerts()
        self.assertEqual((len(again), again[0]['since']), (1, first[0]['since']))
        self.assertEqual(len(self.alerts('chef')), 1)
        self.assertEqual(self.alerts('bartender'), [])
        self.ok(self.api().post(self.url(f'materials/{self.fish.pk}/add-stock'), {'quantity': '1000', 'reason': 'Delivery received'}, format='json'), 201)
        self.assertEqual(self.alerts(), [])

    def test_22_count_records_variance_and_alerts_above_the_threshold(self):
        near = self.ok(self.api('chef').post(self.url(f'materials/{self.fish.pk}/count'), {'countedQuantity': '9500', 'reason': 'Daily count'}, format='json'))
        self.assertEqual((D(near['variance']), near['high']), (-500, False))
        far = self.ok(self.api('chef').post(self.url(f'materials/{self.fish.pk}/count'), {'countedQuantity': '8000', 'reason': 'Daily count'}, format='json'))
        self.assertEqual((D(far['variance']), far['high']), (-1500, True))
        move = InventoryMovement.objects.filter(material=self.fish).latest('pk')
        self.assertEqual((move.movement_type, move.quantity_change, move.actor), ('count-adjustment', -1500, self.users['chef']))
        self.assertEqual([row['type'] for row in self.alerts()], ['high_variance'])
        detail = self.ok(self.api().get(self.url(f'materials/{self.fish.pk}')))
        self.assertEqual(detail['accuracy'], 'unreliable')
        report = self.ok(self.api().get(self.url('reports') + '&type=variance'))
        self.assertEqual((report[0]['material'], report[0]['counts'], report[0]['highVariances'], D(report[0]['totalVariance'])), ('Fish', 2, 1, -2000))
        self.ok(self.api().post(self.url(f'materials/{self.fish.pk}/count'), {'countedQuantity': '8000', 'reason': 'Recount'}, format='json'))
        self.assertEqual(self.alerts(), [])

    def test_23_sold_without_recipe_then_fixed(self):
        ticket = self.send([(self.water, 1, {})])
        self.ok(self.pay(ticket['orderId']))
        overview = self.ok(self.api().get(self.url('overview')))
        self.assertEqual([row['item'] for row in overview['needsRecipe']], ['Bottled water'])
        self.assertEqual(overview['accuracy']['coverage']['percent'], 0)
        self.assertTrue(overview['accuracy']['warnings'])
        self.recipe(self.water, [(self.oil, 1, 'ml')])
        self.assertEqual(self.alerts(), [])

    def test_count_due_negative_stock_and_station_access(self):
        InventoryMaterial.objects.filter(pk=self.spirit.pk).update(last_counted_at=timezone.now() - timedelta(days=1), count_frequency='daily')
        self.assertEqual([(row['type'], row['message']) for row in self.alerts('bartender')], [('count_due', 'Gin bottle')])
        self.assertEqual(self.api('chef').get(self.url(f'materials/{self.spirit.pk}')).status_code, 404)
        used = {'materialId': str(self.fish.pk), 'quantity': '10001', 'reason': 'Kitchen use'}
        self.assertEqual(self.api('bartender').post(self.url('usage'), used, format='json').status_code, 404)
        self.ok(self.api('chef').post(self.url('usage'), used, format='json'))
        self.assertEqual([row['type'] for row in self.alerts('chef')], ['negative_stock'])

    def test_out_of_stock_can_hide_dishes(self):
        self.ok(self.api().put(self.url('settings'), {'hideOutOfStock': True}, format='json'))
        self.ok(self.api().post(self.url('usage'), {'materialId': str(self.fish.pk), 'quantity': '10000', 'reason': 'Kitchen use'}, format='json'))
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.sold_out_on, self.place.service_date())
        self.ok(self.api().post(self.url(f'materials/{self.fish.pk}/add-stock'), {'quantity': '10', 'reason': 'Delivery received'}, format='json'), 201)
        self.dish.refresh_from_db()
        self.assertIsNone(self.dish.sold_out_on)

    def test_dish_margin_and_health_panel(self):
        ticket = self.send([(self.dish, 1, {})])
        self.ok(self.pay(ticket['orderId']))
        row = self.ok(self.api().get(self.url('reports') + '&type=dishes'))[0]
        self.assertEqual((row['dish'], row['sold'], D(row['revenue']), D(row['costOfSales'])), ('Fish and rice', 1, 40, D('5.30')))
        self.assertEqual(self.api().get('/owners/administration/inventory-health/').status_code, 403)
        health = self.ok(self.api('admin').get('/owners/administration/inventory-health/'))
        self.assertEqual((len(health), health[0]['status'], health[0]['coverage']), (1, 'active', 100.0))

    @override_settings(INVENTORY_ALERT_EMAILS=['dev@example.test'])
    def test_mismatch_is_reported(self):
        InventoryMaterial.objects.filter(pk=self.fish.pk).update(stock_quantity=1)
        with patch('restaurant.inventory_tracking.send_mail') as mail:
            result = reconcile(self.place)
        self.assertEqual([row['material'] for row in result.mismatches], ['Fish'])
        mail.assert_called_once()
        self.assertTrue(AdministrationEvent.objects.filter(action__startswith='Stock check found').exists())


class SimulationTests(Fixture, TestCase):
    def test_19_and_20_five_hundred_orders_match_an_outside_calculation(self):
        self.build()
        self.start()
        pick = random.Random(20261227)
        # Recipe use in thousandths of the base unit, worked out by hand and kept apart from the app.
        use = {'dish': {self.fish.pk: 250_000, self.rice.pk: 125_000, self.oil.pk: 15_000}, 'single': {self.spirit.pk: 30_000}, 'double': {self.spirit.pk: 60_000}}
        expected = {self.fish.pk: 10_000_000, self.rice.pk: 20_000_000, self.oil.pk: 5_000_000, self.spirit.pk: 7_000_000}
        menu = {self.dish.pk: self.dish, self.gin.pk: self.gin}
        session = ServiceTableSession.objects.create(table=self.tables[0], opened_by=self.users['manager'])
        for _ in range(500):
            snapshots = snapshots_for(self.place, menu)
            staff = pick.random() < 0.6
            lines = []
            for _ in range(pick.randint(1, 3)):
                kind = pick.choice(['dish', 'single', 'double'] if staff else ['dish', 'single'])
                lines.append((kind, pick.randint(1, 4), staff and pick.random() < 0.1))
            fate = pick.choices(['paid', 'cancelled', 'restored', 'wasted'], [80, 8, 6, 6])[0]
            if staff:
                order = ServiceTicket.objects.create(restaurant=self.place, session=session, request_id=uuid4(), group_id=uuid4(), station_id='kitchen',
                                                     station_label='Kitchen', guest_count=1, total=100, sent_at=timezone.now())
                ServiceTicketLine.objects.bulk_create([ServiceTicketLine(
                    ticket=order, item=self.dish if kind == 'dish' else self.gin, item_name=kind, quantity=count, price=0 if comp else 10, original_price=10,
                    recipe_snapshot=snapshots[self.dish.pk if kind == 'dish' else self.gin.pk],
                    selected_options={} if kind == 'dish' else {'serve': kind}, complimentary_reason='Guest care' if comp else '',
                ) for kind, count, comp in lines])
            else:
                order = Order.objects.create(restaurant=self.place, device=self.tables[1], total_price=100)
                OrderItem.objects.bulk_create([OrderItem(
                    order=order, item=self.dish if kind == 'dish' else self.gin, quantity=count, price=10,
                    recipe_snapshot=snapshots[self.dish.pk if kind == 'dish' else self.gin.pk]) for kind, count, _ in lines])
            if fate == 'cancelled':
                order.status = 'cancelled'
                order.save()
                continue
            for part in (50, 100):
                if staff:
                    order.paid_amount = part
                    order.save(update_fields=['paid_amount'])
                else:
                    order.amount_paid, order.payment_status = part, 'paid' if part == 100 else 'partially_paid'
                    order.save(update_fields=['amount_paid', 'payment_status'])
            entries = InventoryDeduction.objects.filter(order_source='staff' if staff else 'qr', order_id=str(order.pk))
            self.assertEqual(entries.count(), len(lines))
            if fate != 'paid':
                for entry in entries:
                    correct_deduction(entry, 'returned' if fate == 'restored' else 'recorded_as_waste', 'Simulation', None)
            if fate != 'restored':
                for kind, count, _ in lines:
                    for key, amount in use[kind].items():
                        expected[key] -= amount * count
        self.assertEqual({row.pk: int(row.stock_quantity * (1_000_000 if row.unit == 'kg' else 1000)) for row in InventoryMaterial.objects.all()}, expected)
        result = reconcile(self.place)
        self.assertEqual((result.mismatches, result.recovered_orders, InventoryReconciliation.objects.count()), ([], 0, 1))


class ConcurrencyTests(Fixture, TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_11_payments_at_the_same_instant(self):
        self.build()
        self.start()
        tickets = [self.send([(self.dish, 1, {})], table=0)['orderId']]
        session = ServiceTicket.objects.get().session_id
        tickets += [self.send([(self.dish, 1, {})], session=str(session))['orderId'] for _ in range(7)]
        gate = Barrier(16)

        def pay(ticket):
            close_old_connections()
            try:
                gate.wait(20)
                return self.pay(ticket).status_code
            finally:
                connection.close()

        # Every ticket is paid twice, all at once.
        with ThreadPoolExecutor(16) as pool:
            codes = list(pool.map(pay, tickets * 2))
        self.assertEqual(set(codes), {200})
        self.assertEqual([self.left(self.fish), self.left(self.rice)], [8000, 19])
        self.assertEqual(InventoryDeduction.objects.count(), 8)
        self.assertEqual(reconcile(self.place).mismatches, [])
