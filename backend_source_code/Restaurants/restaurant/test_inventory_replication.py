from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from category.models import Category
from device.models import Device, GuestSession
from item.models import Item
from order.models import Order, QrStationTicket, ServiceTicket
from restaurant.models import Restaurant
from .inventory_models import (
    InventoryAlertState, InventoryBatch, InventoryDeduction, InventoryMaterial, InventoryMovement,
    InventoryOrderDeduction, InventoryRecipeAudit, InventorySettings,
)


class InventoryReplicationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        accounts = {}
        for role in ('owner', 'manager', 'chef', 'bartender', 'staff'):
            accounts[role] = User.objects.create_user(username=role, email=f'{role}@stock.test', role=role)
        cls.accounts = accounts
        cls.restaurant = Restaurant.objects.create(owner=accounts['owner'], resturent_name='Stock Fixture',
                                                   phone_number='+971500161601', plan='pro', has_bar=True)
        cls.offsite = Restaurant.objects.create(owner=accounts['owner'], resturent_name='Other Fixture',
                                                phone_number='+971500161602', plan='pro')
        for role in ('manager', 'chef', 'bartender', 'staff'):
            ChefStaff.objects.create(restaurant=cls.restaurant, user=accounts[role], action='active')
        with patch.object(Device, 'generate_qr_code'):
            cls.table = Device.objects.create(restaurant=cls.restaurant, user=accounts['owner'], table_name='Table 5', table_number='5')
        menu = Category.objects.create(restaurant=cls.restaurant, Category_name='Mains')
        cls.dish = Item.objects.create(restaurant=cls.restaurant, category=menu, item_name='Grilled Chicken', price='25')

    def api(self, role='manager'):
        client = APIClient()
        client.force_authenticate(self.accounts[role])
        return client

    def inv(self, route):
        return f'/api/staff/inventory/{route}/?restaurantId={self.restaurant.pk}'

    def category(self):
        result = self.api().post(self.inv('categories'), {'name': 'Ingredients'}, format='json')
        self.assertEqual(result.status_code, 201, result.data)
        return result.json()['id']

    def material(self, name, unit, stock, category=None, **extra):
        response = self.api().post(self.inv('materials'), {
            'name': name, 'categoryId': category or self.category(), 'unit': unit,
            'initialQuantity': str(stock), 'initialUnitCost': '4.25', **extra,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()['id']

    def stock(self, key):
        return InventoryMaterial.objects.get(pk=key).stock_quantity

    def go_live(self):
        started = self.api().post(self.inv('start-tracking'), {'confirmIncomplete': True}, format='json')
        self.assertEqual(started.status_code, 200, started.data)

    def recipe(self, chicken, oil, role='manager', **more):
        response = self.api(role).post('/api/staff/recipes/', {
            'name': 'Grilled Chicken', 'category': 'Mains', 'portionSize': '1 portion',
            'itemId': self.dish.pk, 'prepMinutes': 15, 'cookMinutes': 20,
            'image': 'data:image/png;base64,iVBORw0KGgo=', 'steps': ['Grill the chicken'],
            'ingredients': [{'materialId': chicken, 'quantity': '150', 'unit': 'g'},
                            {'materialId': oil, 'quantity': '20', 'unit': 'ml'}], **more,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()

    def test_fefo_stock_use_count_and_shortage(self):
        soon = (timezone.now().date() + timedelta(days=3)).isoformat()
        later = (timezone.now().date() + timedelta(days=28)).isoformat()
        material = self.material('Flour', 'kg', 2, initialExpiryDate=soon, minimumQuantity='1')
        manager, chef = self.api(), self.api('chef')
        self.assertEqual(chef.post(self.inv(f'materials/{material}/add-stock'), {'quantity': '3', 'reason': 'Delivery received',
                                                                                'unitCost': '10'}, format='json').status_code, 403)
        added = chef.post(self.inv(f'materials/{material}/add-stock'), {'quantity': '3', 'reason': 'Delivery received', 'expiryDate': later}, format='json')
        self.assertEqual(added.status_code, 201, added.data)
        use = chef.post(self.inv('usage'), {'materialId': material, 'quantity': '1.25', 'reason': 'Kitchen use'}, format='json')
        self.assertEqual(use.status_code, 200, use.data)
        self.assertEqual(self.stock(material), Decimal('3.7500'))
        self.assertEqual(InventoryBatch.objects.get(material_id=material, expiry_date=soon).quantity_remaining, Decimal('0.7500'))
        self.assertEqual(InventoryBatch.objects.get(material_id=material, expiry_date=later).quantity_remaining, Decimal('3.0000'))
        counted = manager.post(self.inv(f'materials/{material}/count'), {'countedQuantity': '3.5', 'reason': 'Physical count'}, format='json')
        self.assertEqual(Decimal(counted.json()['difference']), Decimal('-0.2500'))
        exceeded = chef.post(self.inv('usage'), {'materialId': material, 'quantity': '4', 'reason': 'Wastage'}, format='json')
        self.assertEqual(exceeded.json()['alert'], 'Usage exceeded recorded stock')
        self.assertEqual(self.stock(material), Decimal('-0.5000'))
        self.assertTrue(InventoryMovement.objects.filter(material_id=material, movement_type='waste', batch__isnull=True, quantity_change='-0.5').exists())
        self.assertFalse(InventoryBatch.objects.filter(material_id=material, quantity_remaining__lt=0).exists())
        chef_data = chef.get(self.inv(f'materials/{material}')).json()
        self.assertNotIn('unitCost', chef_data['batches'][0])
        self.assertNotIn('totalCost', chef_data['movements'][0])

    def test_draft_receiving_once_and_price_visibility(self):
        material = self.material('Oil', 'l', 1)
        manager, chef = self.api(), self.api('chef')
        purchase = manager.post(self.inv('purchases'), {
            'status': 'draft', 'lines': [{'materialId': material, 'quantity': '3', 'unitPrice': '5'}],
        }, format='json')
        self.assertEqual(purchase.status_code, 201, purchase.data)
        record = purchase.json()['id']
        self.assertEqual(self.stock(material), Decimal('1'))
        received = chef.post(self.inv(f'purchases/{record}/receive'), {}, format='json')
        self.assertEqual(received.status_code, 200, received.data)
        self.assertNotIn('totalAmount', received.json())
        self.assertNotIn('unitPrice', received.json()['lines'][0])
        self.assertEqual(self.stock(material), Decimal('4'))
        self.assertEqual(manager.post(self.inv(f'purchases/{record}/receive'), {}, format='json').status_code, 409)
        self.assertEqual(Decimal(manager.get(self.inv(f'purchases/{record}')).json()['totalAmount']), Decimal('15'))
        self.assertEqual(manager.get(self.inv('reports') + '&type=history').status_code, 200)
        self.assertEqual(chef.get(self.inv('reports') + '&type=valuation').status_code, 403)

    def test_expiry_alert_states_and_guarded_settings(self):
        expired = (timezone.now().date() - timedelta(days=1)).isoformat()
        material = self.material('Butter', 'kg', 1, minimumQuantity='2', initialExpiryDate=expired)
        manager, chef = self.api(), self.api('chef')
        self.assertEqual(manager.get(self.inv('alerts')).json(), [])
        self.go_live()
        first = manager.get(self.inv('alerts')).json()
        self.assertEqual([row['type'] for row in first], ['low_stock', 'expired'])
        self.assertIsNotNone(first[0]['since'])
        self.assertEqual(first[0]['since'], manager.get(self.inv('alerts')).json()[0]['since'])
        chef.post(self.inv('usage'), {'materialId': material, 'quantity': '1', 'reason': 'Expired'}, format='json')
        self.assertEqual([row['type'] for row in manager.get(self.inv('alerts')).json()], ['out_of_stock'])
        manager.post(self.inv(f'materials/{material}/add-stock'), {'quantity': '3', 'reason': 'Delivery received'}, format='json')
        self.assertEqual(manager.get(self.inv('alerts')).json(), [])
        state = InventoryAlertState.objects.get(restaurant=self.restaurant, key=f'material:{material}')
        self.assertIsNone(state.since)
        self.assertEqual(chef.get(self.inv('settings')).status_code, 403)
        self.assertEqual(self.api('staff').get(self.inv('overview')).status_code, 403)
        self.assertEqual(manager.put(self.inv('settings'), {'expirySoonDays': 22, 'expiryWatchDays': 12}, format='json').status_code, 400)
        InventorySettings.objects.filter(restaurant=self.restaurant).update(enabled=False)
        for route in ('overview', 'settings', 'alerts'):
            blocked = manager.get(self.inv(route))
            self.assertEqual((blocked.status_code, blocked.json()['detail']), (403, 'Not included in your plan'))
        self.assertEqual(manager.get('/api/staff/recipes/').status_code, 403)
        self.assertTrue(InventoryMaterial.objects.filter(pk=material).exists())

    def test_restaurant_scope_and_recipe_units(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        chef, manager = self.api('chef'), self.api()
        recipe = self.recipe(chicken, oil)
        self.assertNotIn('costPerPortion', chef.get(f'/api/staff/recipes/{recipe["id"]}/').json())
        viewed = self.api().get(f'/api/staff/recipes/{recipe["id"]}/').json()
        self.assertEqual(viewed['ingredients'][1]['materialId'], oil)
        self.assertEqual(Decimal(viewed['costPerPortion']), Decimal('0.72'))
        self.assertEqual(self.api('staff').get('/api/staff/recipes/').status_code, 403)
        self.assertEqual(chef.patch(f'/api/staff/recipes/{recipe["id"]}/', {'chefNote': 'x'}, format='json').status_code, 403)
        incompatible = manager.patch(f'/api/staff/recipes/{recipe["id"]}/', {
            'ingredients': [{'materialId': chicken, 'quantity': '2', 'unit': 'l'}],
        }, format='json')
        self.assertEqual(incompatible.status_code, 400)
        self.assertEqual(len(chef.get(f'/api/staff/recipes/{recipe["id"]}/').json()['ingredients']), 2)
        self.assertEqual(chef.get(f'/api/staff/inventory/overview/?restaurantId={self.offsite.pk}').status_code, 403)
        self.assertEqual(self.api().post(self.inv(f'materials/{chicken}/archive'), {}, format='json').status_code, 409)
        self.assertEqual(manager.delete(f'/api/staff/recipes/{recipe["id"]}/').status_code, 204)
        self.assertEqual(chef.get('/api/staff/recipes/').json(), [])

    def test_table_service_uses_the_order_snapshot_and_ignores_kitchen_status(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        recipe = self.recipe(chicken, oil)
        self.go_live()
        waiter, manager = self.api('staff'), self.api()
        order = self.table_service_order(quantity=2)
        ticket_id = order['orderId']
        line = ServiceTicket.objects.get(pk=ticket_id).lines.get()
        self.assertEqual(line.recipe_snapshot['ingredients'][0]['quantityPerPortion'], '150.0000')
        self.assertTrue(line.recipe_snapshot['complete'])
        self.assertEqual(line.recipe_snapshot['recipeId'], recipe['id'])
        # The recipe changes, then disappears. The order keeps its copy.
        revised = manager.patch(f'/api/staff/recipes/{recipe["id"]}/', {
            'ingredients': [{'materialId': chicken, 'quantity': '200', 'unit': 'g'}],
        }, format='json')
        self.assertEqual(revised.status_code, 200, revised.data)
        self.assertEqual(manager.delete(f'/api/staff/recipes/{recipe["id"]}/').status_code, 204)
        self.assertEqual(manager.post(self.inv(f'materials/{oil}/archive'), {}, format='json').status_code, 204)
        status_url = self.prepare_service_order(order)
        ready = waiter.patch(status_url, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json')
        self.assertEqual(ready.status_code, 200, ready.data)
        self.assertEqual(self.stock(chicken), Decimal('5'))
        self.assertFalse(InventoryDeduction.objects.exists())
        cash = manager.post(f'/api/staff/orders/{ticket_id}/cash/', {'amount': '50'}, format='json')
        self.assertEqual(cash.status_code, 200, cash.data)
        self.assertEqual(self.stock(chicken), Decimal('4.7'))
        self.assertEqual(self.stock(oil), Decimal('0.96'))
        entry = InventoryDeduction.objects.get(order_id=ticket_id)
        self.assertEqual(entry.movements.count(), 2)
        self.assertEqual({row.actor for row in entry.movements.all()}, {self.accounts['manager']})
        self.assertEqual(entry.menu_item_id, self.dish.pk)
        self.assertEqual(entry.details['tableNumber'], '5')
        summary = manager.get(self.inv('recipe-deductions') + f'&source=staff&orderId={ticket_id}').json()
        self.assertEqual((summary[0]['status'], summary[0]['deductedItems'], summary[0]['unresolvedItems']), ('deducted', 1, 0))
        self.assertEqual(self.api('chef').get(self.inv('recipe-deductions')).status_code, 403)
        again = manager.post(f'/api/staff/orders/{ticket_id}/cash/', {'amount': '50'}, format='json')
        self.assertEqual(again.status_code, 200, again.data)
        self.assertEqual(self.stock(chicken), Decimal('4.7'))

    def test_qr_cash_deducts_when_recorded_and_can_be_returned_after_a_refund(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', '.1', group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
        self.go_live()
        guest = GuestSession.objects.create(device=self.table, session_token='synthetic-qr-stock', is_private=True)
        created = APIClient().post('/api/customer/orders/', {'request_id': str(uuid4()), 'payment_method': 'cash',
                                                              'order_items': [{'item': self.dish.pk, 'quantity': 2}]},
                                   format='json', HTTP_X_GUEST_SESSION_TOKEN=guest.session_token)
        self.assertEqual(created.status_code, 201, created.data)
        order = Order.objects.get(pk=created.json()['id'])
        station = QrStationTicket.objects.get(order=order)
        chef = self.api('chef')
        for status in ('preparing', 'ready'):
            changed = chef.patch(f'/api/staff/qr/stations/{station.pk}/status/', {'status': status}, format='json')
            self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(self.stock(chicken), Decimal('.1000'))
        self.assertFalse(InventoryDeduction.objects.exists())
        cashier = self.api('owner')
        paid = cashier.patch(f'/owners/orders/confirm-cash/{order.pk}/', {}, format='json')
        self.assertEqual(paid.status_code, 200, paid.data)
        self.assertEqual(self.stock(chicken), Decimal('-.2000'))
        delivered = cashier.patch(f'/owners/orders/status/{order.pk}/', {'status': 'delivered'}, format='json')
        self.assertEqual(delivered.status_code, 200, delivered.data)
        self.assertEqual(self.stock(chicken), Decimal('-.2000'))
        self.assertEqual(self.stock(oil), Decimal('.9600'))
        self.assertTrue(InventoryMovement.objects.filter(material_id=chicken, movement_type='sale', batch__isnull=True).exists())
        order.refresh_from_db()
        order.payments.update(status='refunded')
        Order.objects.filter(pk=order.pk).update(payment_status='unpaid', amount_paid=0)
        entry = InventoryDeduction.objects.get(order_id=order.pk)
        self.assertTrue(entry.details['exceeded'])
        self.assertEqual(entry.details['shortageMaterialIds'], [chicken])
        self.assertTrue(InventoryOrderDeduction.objects.get(order_source='qr', order_id=order.pk).exceeded)
        correction = self.api().post(self.inv(f'served-item-dispositions/{entry.order_item_id}'), {
            'disposition': 'returned', 'note': 'Verified returned ingredients',
        }, format='json')
        self.assertEqual(correction.status_code, 200, correction.data)
        entry.refresh_from_db()
        self.assertEqual(entry.disposition_by, self.accounts['manager'])
        self.assertIsNotNone(entry.disposition_at)
        self.assertEqual(self.stock(chicken), Decimal('.1000'))
        self.assertEqual(self.stock(oil), Decimal('1.0000'))
        self.assertEqual(self.api().post(self.inv(f'served-item-dispositions/{entry.order_item_id}'), {
            'disposition': 'returned', 'note': 'Duplicate disposition',
        }, format='json').status_code, 409)

    def table_service_order(self, prior=None, quantity=1):
        payload = {'restaurantId': self.restaurant.pk, 'tableId': self.table.pk, 'stationId': 'kitchen',
                   'requestId': str(uuid4()), 'sessionId': prior['sessionId'] if prior else None, 'guestCount': 2,
                   'items': [{'foodItemId': self.dish.pk, 'quantity': quantity}]}
        result = self.api('staff').post('/api/staff/orders', payload, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        return result.json()

    def pay(self, order, amount=None):
        total = ServiceTicket.objects.get(pk=order['orderId']).total
        result = self.api().post(f"/api/staff/orders/{order['orderId']}/cash/", {'amount': str(amount or total)}, format='json')
        self.assertEqual(result.status_code, 200, result.data)

    def prepare_service_order(self, order):
        route = f"/api/staff/orders/{order['orderId']}/status/"
        chef = self.api('chef')
        for current, new in (('pending', 'preparing'), ('preparing', 'ready')):
            result = chef.patch(route, {'expectedStatus': current, 'status': new}, format='json')
            self.assertEqual(result.status_code, 200, result.data)
        return route

    def test_canonical_recipe_request_legacy_ingredient_and_audit(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        chef = self.api()
        self.go_live()
        body = {
            'name': 'Canonical Chicken', 'category': 'Grill', 'portionSize': '1 plate',
            'menuItemId': self.dish.pk, 'imageData': '/staff-menu/test/chicken.webp',
            'ingredients': [
                {'name': 'Chicken', 'quantity': '150 g', 'materialId': chicken, 'quantityPerPortion': 150, 'unit': 'g'},
                {'name': 'Salt', 'quantity': 'To taste'},
            ], 'steps': ['Grill the chicken.'],
        }
        invalid = chef.post('/api/staff/recipes/', {**body, 'extra': 'unexpected'}, format='json')
        self.assertEqual(invalid.status_code, 400)
        create = chef.post('/api/staff/recipes/', body, format='json')
        self.assertEqual(create.status_code, 201, create.data)
        recipe = create.json()
        self.assertEqual(recipe['menuItemId'], self.dish.pk)
        self.assertEqual(recipe['imageData'], body['imageData'])
        self.assertEqual(recipe['ingredients'][0]['quantityPerPortion'], '150.0000')
        self.assertEqual(recipe['ingredients'][1]['quantity'], 'To taste')
        self.assertNotIn('costPerPortion', self.api().get(f"/api/staff/recipes/{recipe['id']}/").json())
        created = InventoryRecipeAudit.objects.get(recipe_id=recipe['id'], action='created')
        self.assertEqual(created.actor, self.accounts['manager'])

        order = self.table_service_order()
        snapshot = ServiceTicket.objects.get(pk=order['orderId']).lines.get().recipe_snapshot
        self.assertFalse(snapshot['complete'])
        self.assertEqual(snapshot['missingIngredients'], ['Salt'])
        self.pay(order)
        self.assertEqual(self.stock(chicken), Decimal('5.0000'))
        entry = InventoryDeduction.objects.get(order_id=order['orderId'])
        self.assertEqual(entry.status, 'needs_recipe')
        self.assertEqual(entry.details['missingIngredients'], ['Salt'])
        self.assertEqual(InventoryOrderDeduction.objects.get(order_id=order['orderId']).status, 'unresolved')

        route = f"/api/staff/recipes/{recipe['id']}/"
        updated = chef.patch(route, {'chefNote': 'Updated by chef'}, format='json')
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.json()['ingredients'], recipe['ingredients'])
        self.assertEqual(chef.delete(route).status_code, 204)
        self.assertEqual(set(InventoryRecipeAudit.objects.filter(recipe_id=recipe['id']).values_list('action', flat=True)),
                         {'created', 'updated', 'deleted'})

    def test_legacy_inventory_recipe_links_update_the_linked_library_recipe(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        recipe = self.recipe(chicken, oil)
        manager = self.api()
        route = self.inv('recipe-links')
        updated = manager.put(route, {'itemId': self.dish.pk,
                                      'ingredients': [{'materialId': chicken, 'quantity': '170', 'unit': 'g'}]}, format='json')
        self.assertEqual(updated.status_code, 200, updated.data)
        library = manager.get(f"/api/staff/recipes/{recipe['id']}/").json()
        self.assertEqual(library['ingredients'][0]['quantityPerPortion'], '170.0000')
        self.assertEqual(len(library['ingredients']), 1)
        self.assertEqual(manager.get(route + f'&itemId={self.dish.pk}').json()[0]['ingredients'][0]['materialId'], chicken)
        self.assertEqual(self.api('chef').put(route, {}, format='json').status_code, 403)

    def test_missing_snapshot_is_flagged_and_cancelled_order_is_skipped(self):
        self.material('Chicken', 'kg', 5)
        self.go_live()
        order = self.table_service_order()
        ServiceTicket.objects.get(pk=order['orderId']).lines.update(recipe_snapshot=None)
        self.pay(order)
        self.assertEqual(InventoryDeduction.objects.get(order_id=order['orderId']).details['reason'], 'missing_snapshot')
        pending = self.table_service_order(order)
        snapshot = ServiceTicket.objects.get(pk=pending['orderId']).lines.get().recipe_snapshot
        self.assertTrue(snapshot['missingRecipe'])
        cancelled = self.api('staff').post(f"/api/staff/orders/{pending['orderId']}/cancel/",
                                           {'reason': 'Guest changed their mind'}, format='json')
        self.assertEqual(cancelled.status_code, 202, cancelled.data)
        approval = self.api().post(f"/api/staff/order-changes/{cancelled.json()['requestId']}/decision/",
                                   {'decision': 'approve', 'reason': 'Cancellation confirmed'}, format='json')
        self.assertEqual(approval.status_code, 200, approval.data)
        self.assertFalse(InventoryDeduction.objects.filter(order_id=pending['orderId']).exists())
        missing = self.table_service_order(order)
        self.pay(missing)
        self.assertEqual(InventoryDeduction.objects.get(order_id=missing['orderId']).details['reason'], 'missing_recipe')

    def test_unknown_material_never_blocks_payment(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
        self.go_live()
        order = self.table_service_order()
        line = ServiceTicket.objects.get(pk=order['orderId']).lines.get()
        line.recipe_snapshot['ingredients'][1]['materialId'] = str(uuid4())
        line.save(update_fields=['recipe_snapshot'])
        self.pay(order)
        self.assertEqual(self.stock(chicken), Decimal('5'))
        entry = InventoryDeduction.objects.get(order_id=order['orderId'])
        self.assertEqual((entry.status, entry.details['missingIngredients']), ('needs_recipe', ['Kitchen oil']))

    def test_legacy_snapshot_and_waste_disposition_do_not_restore_stock(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
        self.go_live()
        order = self.table_service_order()
        line = ServiceTicket.objects.get(pk=order['orderId']).lines.get()
        line.recipe_snapshot = [{'materialId': chicken, 'materialName': 'Chicken', 'quantity': '150', 'unit': 'g'}]
        line.save(update_fields=['recipe_snapshot'])
        self.pay(order)
        self.assertEqual(self.stock(chicken), Decimal('4.8500'))
        path = self.inv(f'served-item-dispositions/{line.pk}')
        payload = {'source': 'staff', 'disposition': 'recorded_as_waste', 'note': 'Served item discarded'}
        self.assertEqual(self.api().post(path, payload, format='json').status_code, 409)
        # Apply the refunded state from the synthetic disposition fixture only.
        ServiceTicket.objects.filter(pk=order['orderId']).update(paid_amount=0)
        self.assertEqual(self.api('chef').post(path, payload, format='json').status_code, 403)
        result = self.api().post(path, payload, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.json()['disposition'], 'recorded_as_waste')
        self.assertEqual(self.stock(chicken), Decimal('4.8500'))
        waste = InventoryMovement.objects.get(material_id=chicken, movement_type='waste')
        self.assertEqual(waste.quantity_change, Decimal('0'))
        self.assertEqual(waste.disposition_quantity, Decimal('0.15'))
