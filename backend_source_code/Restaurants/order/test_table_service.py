from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from category.models import Category
from customer.models import Customer, CustomerRestaurantLink
from device.models import Device, Reservation
from item.models import Item
from restaurant.models import BrandConfig, Restaurant
from .models import Order, OrderItem, ServiceTableSession, ServiceTicket


class TableServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def user(role, super_admin=False):
            return User.objects.create_user(username=role, email=f'{role}@fixture.test', password='synthetic-password',
                                            role=role, is_staff=super_admin, is_superuser=super_admin)
        cls.owner, cls.waiter, cls.chef, cls.bar = (user(role) for role in ('owner', 'staff', 'chef', 'bartender'))
        cls.admin = user('admin', super_admin=True)
        cls.other_waiter = User.objects.create_user(username='other', email='other@fixture.test', role='staff')
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, resturent_name='Fixture House', location='Dubai',
                                                    phone_number='+971500142248', has_bar=True, bar_label='Cocktail Bar',
                                                    service_charge_percent=10, vat_percent=5)
        for account in (cls.waiter, cls.chef, cls.bar, cls.other_waiter):
            ChefStaff.objects.create(restaurant=cls.restaurant, user=account, action='active')
        cls.table = Device.objects.create(user=cls.owner, restaurant=cls.restaurant, table_name='Table 1')
        food = Category.objects.create(restaurant=cls.restaurant, Category_name='Mains')
        bar = Category.objects.create(restaurant=cls.restaurant, Category_name='Drinks', menu_section='bar')
        cls.food_item = Item.objects.create(restaurant=cls.restaurant, category=food, item_name='Pasta', price='20')
        cls.drink = Item.objects.create(restaurant=cls.restaurant, category=bar, item_name='Spritz', price='32',
                                        station_id='bar', is_alcoholic=True, double_upgrade_price='12.50')

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def draft(self, item, station='kitchen', **extra):
        return {'requestId': str(uuid4()), 'restaurantId': self.restaurant.pk, 'tableId': self.table.pk,
                'sessionId': None, 'guestCount': 2, 'stationId': station,
                'items': [{'foodItemId': item.pk, 'quantity': 2}], **extra}

    def send(self, payload):
        response = self.api(self.waiter).post('/api/staff/orders', payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def snapshot(self, user):
        response = self.api(user).get('/api/staff/snapshot/')
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def status(self, user, ticket, next_status, expected):
        return self.api(user).patch(f'/api/staff/orders/{ticket}/status', {'status': next_status, 'expectedStatus': expected}, format='json')

    def test_mixed_round_replays_and_station_owners_see_only_own_lines(self):
        group = str(uuid4())
        first = self.draft(self.food_item, ticketGroupId=group, tableVersion=None, notes='Share', allergies='Nuts', drinksTiming='with_food')
        kitchen = self.send(first)
        wrong = self.draft(self.drink, **{'sessionId': kitchen['sessionId'], 'ticketGroupId': group})
        self.assertEqual(self.api(self.waiter).post('/api/staff/orders', wrong, format='json').status_code, 409)
        self.assertEqual(ServiceTicket.objects.count(), 1)
        second = self.draft(self.drink, 'bar', sessionId=kitchen['sessionId'], tableVersion=kitchen['tableVersion'],
                            ticketGroupId=group, drinksTiming='with_food')
        second['items'][0]['selectedOptions'] = {'serve': 'double'}
        bar = self.send(second)
        self.assertEqual(self.send({**second, 'notes': 'Changed retry'})['orderId'], bar['orderId'])
        self.assertTrue(self.send(second)['replayed'])
        self.assertEqual(ServiceTicket.objects.count(), 2)
        self.assertEqual(ServiceTableSession.objects.count(), 1)
        self.assertEqual(ServiceTicket.objects.get(pk=bar['orderId']).lines.get().price, 44.50)
        self.assertEqual(str(ServiceTicket.objects.get(pk=bar['orderId']).total), '102.80')
        bar_view, kitchen_view = self.snapshot(self.bar), self.snapshot(self.chef)
        self.assertEqual([ticket['id'] for ticket in kitchen_view['tickets']], [kitchen['orderId']])
        self.assertEqual([ticket['id'] for ticket in bar_view['tickets']], [bar['orderId']])
        self.assertNotIn('total', bar_view['tickets'][0])
        self.assertNotIn('price', bar_view['tickets'][0]['items'][0])
        self.assertEqual(self.status(self.chef, bar['orderId'], 'preparing', 'pending').status_code, 404)
        self.assertEqual(self.status(self.other_waiter, kitchen['orderId'], 'delivered', 'ready').status_code, 404)
        self.assertFalse(self.snapshot(self.other_waiter)['tickets'])
        self.assertEqual(self.status(self.chef, kitchen['orderId'], 'preparing', 'pending').status_code, 200)
        self.assertEqual(self.status(self.chef, kitchen['orderId'], 'ready', 'pending').status_code, 409)
        ready = self.status(self.chef, kitchen['orderId'], 'ready', 'preparing')
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(self.snapshot(self.waiter)['notifications'][0]['ticketId'], kitchen['orderId'])
        self.assertEqual(self.snapshot(self.waiter)['tickets'][0]['groupStatus'], 'preparing')
        self.assertEqual(self.status(self.waiter, kitchen['orderId'], 'delivered', 'ready').status_code, 200)
        self.assertFalse(self.snapshot(self.waiter)['notifications'])

    def test_ready_feed_is_station_specific_scoped_and_idempotent(self):
        group = str(uuid4())
        kitchen = self.send(self.draft(self.food_item, ticketGroupId=group))
        bar_draft = self.draft(self.drink, 'bar', ticketGroupId=group, sessionId=kitchen['sessionId'],
                               tableVersion=kitchen['tableVersion'])
        bar_draft['items'][0]['selectedOptions'] = {'serve': 'double'}
        bar = self.send(bar_draft)
        kitchen_id, bar_id = kitchen['orderId'], bar['orderId']
        waiter, other = self.api(self.waiter), self.api(self.other_waiter)
        feed = '/api/staff/notifications'
        self.assertEqual(waiter.get(feed).json(), [])
        self.assertEqual(self.api(self.owner).get(feed).status_code, 403)
        self.assertEqual(self.api(self.chef).get(feed).status_code, 403)

        self.assertEqual(self.status(self.chef, kitchen_id, 'preparing', 'pending').status_code, 200)
        first_ready = self.status(self.chef, kitchen_id, 'ready', 'preparing').json()
        self.assertTrue(first_ready['changed'])
        self.assertEqual(self.status(self.chef, kitchen_id, 'ready', 'preparing').status_code, 409)
        duplicate = self.status(self.chef, kitchen_id, 'ready', 'ready').json()
        self.assertFalse(duplicate['changed'])
        self.assertEqual(duplicate['readyAt'], first_ready['readyAt'])
        self.assertIsNone(duplicate['undo'])
        first_notice, = waiter.get(feed).json()
        self.assertEqual(first_notice['sourceId'], kitchen_id)
        self.assertEqual(first_notice['detail'], 'Table 1 · Kitchen ready')
        self.assertEqual(first_notice['href'], f'/ts/staffadmindashboard/orders?orderId={kitchen_id}')
        self.assertEqual(other.get(feed).json(), [])

        detail_url = f'/api/staff/orders/{kitchen_id}/station-detail/'
        detail = self.api(self.chef).get(detail_url).json()
        self.assertEqual([event['toStatus'] for event in detail['timeline']], ['preparing', 'ready'])
        self.assertEqual(detail['timeline'][-1]['actor'], self.chef.username)
        self.assertNotIn('price', detail['items'][0])
        self.assertEqual(self.api(self.bar).get(detail_url).status_code, 404)
        self.assertEqual(waiter.get(detail_url).status_code, 403)

        self.assertEqual(self.status(self.bar, bar_id, 'preparing', 'pending').status_code, 200)
        self.assertEqual(self.status(self.bar, bar_id, 'ready', 'preparing').status_code, 200)
        self.assertEqual({notice['sourceId'] for notice in waiter.get(feed).json()}, {kitchen_id, bar_id})
        ServiceTicket.objects.filter(pk=bar_id).update(ready_at=timezone.now() - timedelta(minutes=31))
        self.assertEqual(next(notice for notice in waiter.get(feed).json() if notice['sourceId'] == bar_id)['title'], 'Collection overdue')
        self.assertEqual(self.status(self.waiter, kitchen_id, 'delivered', 'ready').status_code, 200)
        self.assertEqual([notice['sourceId'] for notice in waiter.get(feed).json()], [bar_id])
        self.assertEqual(self.status(self.bar, bar_id, 'preparing', 'ready').status_code, 200)
        self.assertEqual(waiter.get(feed).json(), [])
        self.assertEqual(self.status(self.bar, bar_id, 'ready', 'preparing').status_code, 200)
        ServiceTableSession.objects.filter(pk=kitchen['sessionId']).update(closed_at=timezone.now())
        self.assertEqual(waiter.get(feed).json(), [])

    def test_table_with_an_unpaid_bill_stays_open_until_paid_or_a_manager_decides(self):
        ticket = self.send(self.draft(self.food_item))
        path = f'/api/staff/tables/{self.table.pk}/close/'
        self.assertEqual(self.api(self.waiter).post(path).status_code, 409)
        ServiceTicket.objects.filter(pk=ticket['orderId']).update(status='delivered')
        self.assertEqual(self.api(self.waiter).post(path).status_code, 409)
        self.assertEqual(self.api(self.waiter).post(path, {'leaveUnpaid': True}, format='json').status_code, 409)
        self.assertEqual(self.api(self.owner).post(path).status_code, 409)
        closed = self.api(self.owner).post(path, {'leaveUnpaid': True}, format='json')
        self.assertEqual(closed.status_code, 200, closed.data)
        saved = ServiceTicket.objects.get(pk=ticket['orderId'])
        self.assertTrue(saved.events.filter(action='table.closed_unpaid', actor=self.owner).exists())

    def test_paid_table_can_be_closed(self):
        ticket = self.send(self.draft(self.food_item))
        saved = ServiceTicket.objects.get(pk=ticket['orderId'])
        saved.status, saved.paid_amount = 'delivered', saved.total
        saved.save()
        path = f'/api/staff/tables/{self.table.pk}/close/'
        self.assertEqual(self.api(self.waiter).post(path).status_code, 200)

    def test_owner_sales_figures_include_table_service(self):
        food = ServiceTicket.objects.get(pk=self.send(self.draft(self.food_item))['orderId'])
        def drink():
            return self.draft(self.drink, 'bar', sessionId=str(food.session_id),
                              items=[{'foodItemId': self.drink.pk, 'quantity': 2,
                                      'selectedOptions': {'serve': 'single'}}])

        drinks = ServiceTicket.objects.get(pk=self.send(drink())['orderId'])
        cancelled = ServiceTicket.objects.get(pk=self.send(drink())['orderId'])
        ServiceTicket.objects.filter(pk=food.pk).update(status='delivered', paid_amount=food.total)
        ServiceTicket.objects.filter(pk=cancelled.pk).update(status='cancelled')
        ServiceTicket.objects.filter(pk=drinks.pk).update(group_id=food.group_id)
        qr_order = Order.objects.create(restaurant=self.restaurant, device=self.table, total_price=20, status='completed',
                                        payment_status='paid', amount_paid=20)
        OrderItem.objects.create(order=qr_order, item=self.food_item, quantity=1, price=20)
        owner, expected = self.api(self.owner), float(food.total) + 20

        today = owner.get('/api/daily-stats').json()
        self.assertEqual((today['totalRevenue'], today['totalOrders']), (expected, 2))
        chart = owner.get('/api/analytics/sales').json()
        self.assertEqual((sum(chart['revenue']), sum(chart['orders'])), (expected, 2))
        self.assertEqual(owner.get('/owners/orders/analytics/').status_code, 200)
        sold = {row['item_name']: row['total_quantity_sold'] for row in owner.get('/owners/most-selling-items/').json()}
        self.assertEqual(sold, {'Pasta': 3, 'Spritz': 2})

    def test_session_opener_can_collect_tickets_submitted_by_another_account(self):
        ticket = self.send(self.draft(self.food_item))['orderId']
        ServiceTicket.objects.filter(pk=ticket).update(waiter=self.owner)
        self.assertEqual(self.status(self.chef, ticket, 'preparing', 'pending').status_code, 200)
        self.assertEqual(self.status(self.chef, ticket, 'ready', 'preparing').status_code, 200)
        notice, = self.api(self.waiter).get('/api/staff/notifications').json()
        self.assertEqual(notice['sourceId'], ticket)
        self.assertEqual(self.status(self.waiter, ticket, 'delivered', 'ready').status_code, 200)

    def test_disabled_bar_uses_kitchen_and_open_tickets_block_disabling(self):
        bar_draft = self.draft(self.drink, 'bar')
        bar_draft['items'][0]['selectedOptions'] = {'serve': 'single'}
        bar = self.send(bar_draft)
        path = f'/owners/registered-restaurants/{self.restaurant.pk}/'
        self.assertEqual(self.api(self.admin).patch(path, {'hasBar': False}, format='json').status_code, 409)
        self.assertEqual(self.api(self.owner).post(f"/api/staff/orders/{bar['orderId']}/cancel/", {'reason': 'Guest changed mind'}, format='json').status_code, 200)
        self.assertEqual(self.api(self.admin).patch(path, {'hasBar': False}, format='json').status_code, 200)
        self.bar.refresh_from_db()
        self.assertFalse(self.bar.is_active)
        self.assertEqual(self.api(self.bar).get('/api/staff/snapshot/').status_code, 403)
        fallback = self.draft(self.drink, sessionId=bar['sessionId'])
        fallback['items'][0]['selectedOptions'] = {'serve': 'single'}
        ticket = self.send(fallback)
        self.assertEqual(ServiceTicket.objects.get(pk=ticket['orderId']).station_id, 'kitchen')
        self.assertEqual(self.api(self.admin).patch(path, {'hasBar': True}, format='json').status_code, 200)
        self.bar.refresh_from_db()
        self.assertTrue(self.bar.is_active)
        self.assertEqual(self.drink.station_id, 'bar')

    def test_payment_hold_and_manager_change_approval(self):
        BrandConfig.objects.create(restaurant=self.restaurant, pay_before_order=True)
        sent = self.send(self.draft(self.food_item))
        ticket = ServiceTicket.objects.get(pk=sent['orderId'])
        self.assertTrue(sent['awaitingPayment'])
        self.assertFalse(self.snapshot(self.chef)['tickets'])
        cash = self.api(self.owner).post(f'/api/staff/orders/{ticket.pk}/cash/', {'amount': str(ticket.total)}, format='json')
        self.assertEqual(cash.status_code, 200, cash.data)
        self.assertEqual(self.snapshot(self.chef)['tickets'][0]['id'], sent['orderId'])
        self.assertEqual(self.api(self.waiter).post(f'/api/staff/orders/{ticket.pk}/cancel/', {'reason': 'Fixture'}, format='json').status_code, 409)

        BrandConfig.objects.filter(restaurant=self.restaurant).update(pay_before_order=False)
        sent = self.send(self.draft(self.food_item, sessionId=sent['sessionId']))
        ticket = ServiceTicket.objects.get(pk=sent['orderId'])
        self.assertEqual(self.status(self.chef, ticket.pk, 'preparing', 'pending').status_code, 200)
        line = ticket.lines.get()
        change = self.api(self.waiter).patch(f'/api/staff/orders/{ticket.pk}/items/{line.pk}/', {'quantity': 1, 'reason': 'One guest left'}, format='json')
        self.assertEqual(change.status_code, 202, change.data)
        self.assertEqual(ticket.lines.get().quantity, 2)
        result = self.api(self.owner).post(f"/api/staff/order-changes/{change.data['requestId']}/decision/", {'decision': 'approve'}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(ticket.lines.get().quantity, 1)

    def test_no_qr_records_appear_and_invalid_first_send_rolls_back_session(self):
        order = Order.objects.create(restaurant=self.restaurant, device=self.table)
        OrderItem.objects.create(order=order, item=self.food_item, price=20)
        self.assertFalse(self.snapshot(self.chef)['tickets'])
        invalid = self.api(self.waiter).post('/api/staff/orders/', self.draft(self.drink, 'bar'), format='json')
        self.assertEqual(invalid.status_code, 400, invalid.data)
        self.assertFalse(ServiceTableSession.objects.exists())
        self.assertFalse(ServiceTicket.objects.exists())

    def test_qr_only_restaurant_cannot_submit_table_service_orders(self):
        Restaurant.objects.filter(pk=self.restaurant.pk).update(ordering_mode='qr')
        response = self.api(self.waiter).post('/api/staff/orders', self.draft(self.food_item), format='json')
        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(ServiceTicket.objects.exists())

    def test_inactive_bartender_stays_inactive_after_bar_is_restored(self):
        User.objects.filter(pk=self.bar.pk).update(is_active=False)
        path = f'/owners/registered-restaurants/{self.restaurant.pk}/'
        for enabled in (False, True):
            response = self.api(self.admin).patch(path, {'hasBar': enabled}, format='json')
            self.assertEqual(response.status_code, 200, response.data)
        self.bar.refresh_from_db()
        self.assertFalse(self.bar.is_active)
        self.assertIsNone(self.bar.staff_roles.get().bar_previous_user_active)

    def test_bartender_team_actions_follow_bar_availability(self):
        owner = self.api(self.owner)
        details = {'email': 'new-bar@fixture.test', 'username': 'new-bar', 'role': 'bartender', 'password': 'synthetic-bartender-password'}
        self.assertEqual(owner.post('/owners/chef-staff/', details, format='json').status_code, 201)
        admin = self.api(self.admin)
        path = f'/owners/registered-restaurants/{self.restaurant.pk}/'
        self.assertEqual(admin.patch(path, {'hasBar': False}, format='json').status_code, 200)
        team = owner.get('/owners/chef-staff/').json()['results']
        self.assertFalse(any(member['role'] == 'bartender' for member in team))
        blocked = owner.post('/owners/chef-staff/', {**details, 'email': 'blocked@fixture.test', 'username': 'blocked'}, format='json')
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(admin.patch(path, {'hasBar': True}, format='json').status_code, 200)
        restored = owner.get('/owners/chef-staff/').json()['results']
        self.assertTrue(any(member['email'] == details['email'] for member in restored))

    def test_station_shows_booked_guest_allergies_and_skips_empty_tickets(self):
        guest = Customer.objects.create(phone='+971500000001', name='Booked guest')
        CustomerRestaurantLink.objects.create(customer=guest, restaurant=self.restaurant, dietary='Shellfish')
        booking = Reservation.objects.create(
            restaurant=self.restaurant, device=self.table, customer_name='Booked guest', guest_no=2, cell_number='971500000001',
            reservation_time=timezone.now(), status='seated', actual_seated_time=timezone.now() - timedelta(days=1),
        )
        ticket = self.send(self.draft(self.food_item))['orderId']
        self.assertEqual(self.snapshot(self.chef)['tickets'][0]['guestAllergies'], '')
        Reservation.objects.filter(pk=booking.pk).update(actual_seated_time=timezone.now())
        self.assertEqual(self.snapshot(self.chef)['tickets'][0]['guestAllergies'], 'Shellfish')
        ServiceTicket.objects.get(pk=ticket).lines.all().delete()
        self.assertEqual(self.snapshot(self.chef)['tickets'], [])
