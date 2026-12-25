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
from restaurant.models import BrandConfig, Restaurant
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

    def recipe(self, chicken, oil, role='chef', **more):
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
        self.assertEqual(manager.put(self.inv('settings'), {'enabled': False}, format='json').status_code, 200)
        self.assertEqual(chef.get(self.inv('overview')).status_code, 403)
        self.assertEqual(manager.get(self.inv('settings')).status_code, 200)
        self.assertEqual(chef.get('/api/staff/recipes/materials/').json(), {'enabled': False, 'materials': []})
        self.assertTrue(InventoryMaterial.objects.filter(pk=material).exists())

    def test_restaurant_scope_and_recipe_units(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        chef = self.api('chef')
        recipe = self.recipe(chicken, oil)
        self.assertNotIn('costPerPortion', recipe)
        viewed = self.api().get(f'/api/staff/recipes/{recipe["id"]}/').json()
        self.assertEqual(viewed['ingredients'][1]['materialId'], oil)
        self.assertEqual(Decimal(viewed['costPerPortion']), Decimal('0.72'))
        self.assertEqual(self.api('bartender').get('/api/staff/recipes/').status_code, 403)
        incompatible = chef.patch(f'/api/staff/recipes/{recipe["id"]}/', {
            'ingredients': [{'materialId': chicken, 'quantity': '2', 'unit': 'l'}],
        }, format='json')
        self.assertEqual(incompatible.status_code, 400)
        self.assertEqual(len(chef.get(f'/api/staff/recipes/{recipe["id"]}/').json()['ingredients']), 2)
        self.assertEqual(chef.get(f'/api/staff/inventory/overview/?restaurantId={self.offsite.pk}').status_code, 403)
        self.assertEqual(self.api().post(self.inv(f'materials/{chicken}/archive'), {}, format='json').status_code, 409)
        self.assertEqual(chef.delete(f'/api/staff/recipes/{recipe["id"]}/').status_code, 204)
        self.assertEqual(chef.get('/api/staff/recipes/').json(), [])

    def test_table_service_snapshot_deducts_at_served_after_payment_and_recipe_delete(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        recipe = self.recipe(chicken, oil)
        BrandConfig.objects.create(restaurant=self.restaurant, pay_before_order=True)
        waiter, chef, manager = self.api('staff'), self.api('chef'), self.api()
        order = waiter.post('/api/staff/orders', {'restaurantId': self.restaurant.pk, 'tableId': self.table.pk, 'stationId': 'kitchen',
                                                'requestId': str(uuid4()), 'sessionId': None, 'guestCount': 2,
                                                'items': [{'foodItemId': self.dish.pk, 'quantity': 2}]}, format='json')
        self.assertEqual(order.status_code, 200, order.data)
        ticket_id = order.json()['orderId']
        line = ServiceTicket.objects.get(pk=ticket_id).lines.get()
        self.assertEqual(line.recipe_snapshot['ingredients'][0]['quantityPerPortion'], '150.0000')
        self.assertTrue(line.recipe_snapshot['complete'])
        self.assertEqual(line.recipe_snapshot['recipeId'], recipe['id'])
        self.assertFalse(InventoryOrderDeduction.objects.exists())
        self.assertEqual(self.stock(chicken), Decimal('5'))
        self.assertEqual(chef.get('/api/staff/snapshot/').json()['tickets'], [])
        cash = manager.post(f'/api/staff/orders/{ticket_id}/cash/', {'amount': '50'}, format='json')
        self.assertEqual(cash.status_code, 200, cash.data)
        self.assertEqual(self.stock(chicken), Decimal('5'))
        revised = chef.patch(f'/api/staff/recipes/{recipe["id"]}/', {
            'ingredients': [{'materialId': chicken, 'quantity': '200', 'unit': 'g'}],
        }, format='json')
        self.assertEqual(revised.status_code, 200, revised.data)
        line.refresh_from_db()
        self.assertEqual(line.recipe_snapshot['ingredients'][0]['quantityPerPortion'], '150.0000')
        self.assertEqual(chef.delete(f'/api/staff/recipes/{recipe["id"]}/').status_code, 204)
        self.assertEqual(manager.post(self.inv(f'materials/{oil}/archive'), {}, format='json').status_code, 204)
        status_url = f'/api/staff/orders/{ticket_id}/status/'
        for old, new in (('pending', 'preparing'), ('preparing', 'ready')):
            changed = chef.patch(status_url, {'expectedStatus': old, 'status': new}, format='json')
            self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(self.stock(chicken), Decimal('5'))
        ready = waiter.patch(status_url, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json')
        self.assertEqual(ready.status_code, 200, ready.data)
        self.assertEqual(self.stock(chicken), Decimal('4.7000'))
        self.assertEqual(self.stock(oil), Decimal('0.9600'))
        entry = InventoryDeduction.objects.get(order_id=ticket_id)
        self.assertEqual(entry.movements.count(), 2)
        self.assertEqual(entry.menu_item_id, self.dish.pk)
        self.assertEqual(entry.details['tableNumber'], '5')
        summary = manager.get(self.inv('recipe-deductions') + f'&source=staff&orderId={ticket_id}').json()
        self.assertEqual(len(summary), 1)
        self.assertEqual((summary[0]['status'], summary[0]['deductedItems'], summary[0]['unresolvedItems']), ('deducted', 1, 0))
        self.assertEqual(summary[0]['tableName'], 'Table 5')
        self.assertEqual(chef.get(self.inv('recipe-deductions')).status_code, 403)
        self.assertEqual(waiter.patch(status_url, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json').status_code, 409)
        self.assertEqual(self.stock(chicken), Decimal('4.7000'))

    def test_qr_cash_and_ready_do_not_deduct_then_delivery_and_explicit_return(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', '.1', group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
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
        cashier = self.api('owner')
        paid = cashier.patch(f'/owners/orders/confirm-cash/{order.pk}/', {}, format='json')
        self.assertEqual(paid.status_code, 200, paid.data)
        self.assertEqual(self.stock(chicken), Decimal('.1000'))
        self.assertFalse(InventoryDeduction.objects.exists())
        delivered = cashier.patch(f'/owners/orders/status/{order.pk}/', {'status': 'delivered'}, format='json')
        self.assertEqual(delivered.status_code, 200, delivered.data)
        self.assertEqual(self.stock(chicken), Decimal('-.2000'))
        self.assertEqual(self.stock(oil), Decimal('.9600'))
        self.assertTrue(InventoryMovement.objects.filter(material_id=chicken, movement_type='recipe_usage', batch__isnull=True).exists())
        order.payments.update(status='refunded')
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
        chef = self.api('chef')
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
        self.assertEqual(created.actor, self.accounts['chef'])

        order = self.table_service_order()
        snapshot = ServiceTicket.objects.get(pk=order['orderId']).lines.get().recipe_snapshot
        self.assertFalse(snapshot['complete'])
        self.assertEqual(snapshot['missingIngredients'], ['Salt'])
        status = self.prepare_service_order(order)
        result = self.api('staff').patch(status, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self.stock(chicken), Decimal('5.0000'))
        entry = InventoryDeduction.objects.get(order_id=order['orderId'])
        self.assertEqual(entry.status, 'needs_recipe')
        self.assertEqual(entry.details['missingIngredients'], ['Salt'])
        self.assertEqual(InventoryOrderDeduction.objects.get(order_id=order['orderId']).status, 'unresolved')

        # Recipe editing remains available even when Inventory material selection is off.
        InventorySettings.objects.update_or_create(restaurant=self.restaurant, defaults={'enabled': False})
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

    def test_no_snapshot_is_never_reconstructed_and_cancelled_order_is_skipped(self):
        policy = InventorySettings.objects.create(restaurant=self.restaurant, recipes_enabled=False)
        order = self.table_service_order()
        self.assertIsNone(ServiceTicket.objects.get(pk=order['orderId']).lines.get().recipe_snapshot)
        policy.recipes_enabled = True
        policy.save()
        status = self.prepare_service_order(order)
        self.assertEqual(self.api('staff').patch(status, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json').status_code, 200)
        self.assertFalse(InventoryOrderDeduction.objects.exists())
        pending = self.table_service_order(order)
        snapshot = ServiceTicket.objects.get(pk=pending['orderId']).lines.get().recipe_snapshot
        self.assertTrue(snapshot['missingRecipe'])
        cancelled = self.api('staff').post(f"/api/staff/orders/{pending['orderId']}/cancel/",
                                           {'reason': 'Guest changed their mind'}, format='json')
        self.assertEqual(cancelled.status_code, 202, cancelled.data)
        approval = self.api().post(f"/api/staff/order-changes/{cancelled.json()['requestId']}/decision/",
                                   {'decision': 'approve', 'reason': 'Cancellation confirmed'}, format='json')
        self.assertEqual(approval.status_code, 200, approval.data)
        self.assertEqual(ServiceTicket.objects.get(pk=pending['orderId']).status, 'cancelled')
        self.assertFalse(InventoryDeduction.objects.exists())

        missing = self.table_service_order(order)
        status = self.prepare_service_order(missing)
        self.assertEqual(self.api('staff').patch(status, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json').status_code, 200)
        self.assertEqual(InventoryDeduction.objects.get(order_id=missing['orderId']).details['reason'], 'missing_recipe')

    def test_missing_material_rolls_back_delivery_and_preserves_stock(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
        order = self.table_service_order()
        ticket = ServiceTicket.objects.get(pk=order['orderId'])
        line = ticket.lines.get()
        line.recipe_snapshot['ingredients'][1]['materialId'] = str(uuid4())
        line.save(update_fields=['recipe_snapshot'])
        status = self.prepare_service_order(order)
        response = self.api('staff').patch(status, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json')
        self.assertEqual(response.status_code, 409, response.data)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'ready')
        self.assertEqual(self.stock(chicken), Decimal('5.0000'))
        self.assertFalse(InventoryDeduction.objects.exists())

    def test_legacy_snapshot_and_waste_disposition_do_not_restore_stock(self):
        group = self.category()
        chicken = self.material('Chicken', 'kg', 5, group)
        oil = self.material('Kitchen oil', 'l', 1, group)
        self.recipe(chicken, oil)
        order = self.table_service_order()
        ticket = ServiceTicket.objects.get(pk=order['orderId'])
        line = ticket.lines.get()
        line.recipe_snapshot = [{'materialId': chicken, 'materialName': 'Chicken', 'quantity': '150', 'unit': 'g'}]
        line.save(update_fields=['recipe_snapshot'])
        status = self.prepare_service_order(order)
        response = self.api('staff').patch(status, {'expectedStatus': 'ready', 'status': 'delivered'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.stock(chicken), Decimal('4.8500'))
        # Apply the cancelled state from the synthetic disposition fixture only.
        ServiceTicket.objects.filter(pk=ticket.pk).update(status='cancelled')
        path = self.inv(f'served-item-dispositions/{line.pk}')
        payload = {'source': 'staff', 'disposition': 'recorded_as_waste', 'note': 'Served item discarded'}
        self.assertEqual(self.api('chef').post(path, payload, format='json').status_code, 403)
        result = self.api().post(path, payload, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.json()['disposition'], 'recorded_as_waste')
        self.assertEqual(self.stock(chicken), Decimal('4.8500'))
        waste = InventoryMovement.objects.get(material_id=chicken, movement_type='recipe_waste')
        self.assertEqual(waste.quantity_change, Decimal('0.0000'))
        self.assertEqual(waste.disposition_quantity, Decimal('0.1500'))
