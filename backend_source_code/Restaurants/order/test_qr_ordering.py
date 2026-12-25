from uuid import uuid4
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from category.models import Category
from device.models import Device, GuestSession
from item.models import Item
from restaurant.models import BrandConfig, Restaurant
from .models import Order, QrStationTicket, QrTicketTransition


class QrOrderingTests(TestCase):
    client_class = APIClient

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(email='qr-owner@fixture.test', username='owner', role='owner')
        cls.chef = User.objects.create_user(email='qr-chef@fixture.test', username='chef', role='chef')
        cls.bar = User.objects.create_user(email='qr-bar@fixture.test', username='bartender', role='bartender')
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, resturent_name='QR Fixture', phone_number='+971500013370',
                                                   ordering_mode='both', has_bar=True, bar_label='Cocktail Bar')
        cls.other = Restaurant.objects.create(owner=cls.owner, resturent_name='Other Fixture', phone_number='+971500013371')
        for account in (cls.chef, cls.bar):
            ChefStaff.objects.create(restaurant=cls.restaurant, user=account, action='active')
        with patch.object(Device, 'generate_qr_code'):
            cls.table = Device.objects.create(restaurant=cls.restaurant, user=cls.owner, table_name='Patio', table_number='5')
            cls.other_table = Device.objects.create(restaurant=cls.other, user=cls.owner, table_name='Patio', table_number='5')
        food = Category.objects.create(restaurant=cls.restaurant, Category_name='Mains')
        drinks = Category.objects.create(restaurant=cls.restaurant, Category_name='Drinks', menu_section='bar')
        unrelated = Category.objects.create(restaurant=cls.other, Category_name='Other')
        cls.food = Item.objects.create(restaurant=cls.restaurant, category=food, item_name='Pasta', price='25.00')
        cls.drink = Item.objects.create(restaurant=cls.restaurant, category=drinks, item_name='Spritz', price='30.00')
        cls.unrelated = Item.objects.create(restaurant=cls.other, category=unrelated, item_name='Other dish', price='50.00')

    def scan(self, data=None, token=None):
        if data is None:
            data = {'restaurant_id': self.restaurant.pk, 'table_number': '5', 'table_name': 'Display only'}
        headers = {'HTTP_X_GUEST_SESSION_TOKEN': token} if token else {}
        return self.client.post('/api/customer/qr/resolve-table/', data, format='json', **headers)

    def ticket(self, token, payload):
        return self.client.post('/api/customer/orders/', payload, format='json', HTTP_X_GUEST_SESSION_TOKEN=token)

    def station(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def order_payload(self):
        return {'request_id': str(uuid4()), 'restaurant': self.restaurant.pk, 'device': self.table.pk,
                'order_items': [{'item': self.food.pk, 'quantity': 2}, {'item': self.drink.pk, 'quantity': 1}],
                'notes': 'Share [TIMING:Spritz=with_food] [PAYMENT:card]'}

    def test_link_context_and_guest_contact_are_scoped(self):
        first = self.scan().json()
        self.assertEqual(first['table_name'], 'Patio')
        self.assertEqual(first['table_number'], '5')
        self.assertEqual(self.scan(token=first['session_token']).json()['guest_session_id'], first['guest_session_id'])
        second = self.scan().json()
        self.assertNotEqual(second['guest_session_id'], first['guest_session_id'])
        legacy = self.client.post('/api/customer/resolve-table/', {'device_id': self.table.pk}, format='json').json()
        self.assertNotIn(legacy['guest_session_id'], [first['guest_session_id'], second['guest_session_id']])
        context = self.client.get('/api/customer/qr/context/', HTTP_X_GUEST_SESSION_TOKEN=first['session_token']).json()
        self.assertEqual(context['restaurantId'], self.restaurant.pk)
        contact = '/api/customer/qr/contact/'
        self.assertEqual(self.client.post(contact, {'name': 'Fixture', 'phone': '1234567', 'consent': True}, format='json',
                                          HTTP_X_GUEST_SESSION_TOKEN=first['session_token']).status_code, 200)
        self.assertEqual(self.client.get(contact, HTTP_X_GUEST_SESSION_TOKEN=second['session_token']).json(), {})
        self.assertEqual(self.client.delete(contact, HTTP_X_GUEST_SESSION_TOKEN=first['session_token']).status_code, 204)
        self.assertEqual(self.client.get(contact, HTTP_X_GUEST_SESSION_TOKEN=first['session_token']).json(), {})
        self.assertEqual(self.scan({'restaurant_id': self.other.pk, 'device_id': self.table.pk}).status_code, 404)
        self.assertEqual(self.scan({'restaurant_id': self.restaurant.pk, 'table_token': 'invalid'}).status_code, 404)
        Restaurant.objects.filter(pk=self.restaurant.pk).update(ordering_mode='staff')
        self.assertEqual(self.scan().json()['code'], 'staff_ordering')
        self.assertEqual(self.ticket(first['session_token'], self.order_payload()).status_code, 403)

    def test_atomic_routing_idempotency_and_guest_tracking(self):
        token = self.scan().json()['session_token']
        other_device_token = self.scan().json()['session_token']
        payload = self.order_payload()
        created = self.ticket(token, payload)
        self.assertEqual(created.status_code, 201, created.data)
        body = created.json()
        self.assertEqual(body['total_price'], '80.00')
        tickets = {ticket['stationId']: ticket['id'] for ticket in body['station_tickets']}
        self.assertEqual(set(tickets), {'kitchen', 'bar'})
        self.assertEqual(self.ticket(token, payload).status_code, 200)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(QrStationTicket.objects.count(), 2)
        url = f"/api/customer/uncomplete/orders/{body['id']}/"
        self.assertEqual(self.client.get(url, HTTP_X_GUEST_SESSION_TOKEN=other_device_token).status_code, 404)
        chef, bar = self.station(self.chef), self.station(self.bar)
        chef_board = chef.get('/api/staff/qr/stations/').json()['tickets']
        bar_board = bar.get('/api/staff/qr/stations/').json()['tickets']
        self.assertEqual([line['name'] for line in chef_board[0]['items']], ['Pasta'])
        self.assertEqual([line['name'] for line in bar_board[0]['items']], ['Spritz'])
        self.assertEqual(bar_board[0]['items'][0]['notes'], 'With food')
        self.assertNotIn('price', bar_board[0]['items'][0])
        self.assertEqual(chef.get('/api/staff/snapshot/').json()['tickets'], [])
        kitchen_url = f"/api/staff/qr/stations/{tickets['kitchen']}/status/"
        bar_url = f"/api/staff/qr/stations/{tickets['bar']}/status/"
        self.assertEqual(chef.patch(bar_url, {'status': 'preparing'}, format='json').status_code, 404)
        self.assertEqual(chef.patch(kitchen_url, {'status': 'preparing'}, format='json').status_code, 200)
        ready = chef.patch(kitchen_url, {'status': 'ready'}, format='json').json()
        repeat = chef.patch(kitchen_url, {'status': 'ready'}, format='json').json()
        self.assertFalse(repeat['changed'])
        self.assertEqual(repeat['readyAt'], ready['readyAt'])
        self.assertEqual(QrTicketTransition.objects.count(), 2)
        status = self.client.get(url, HTTP_X_GUEST_SESSION_TOKEN=token).json()
        self.assertEqual(status['status'], 'preparing')
        self.assertEqual({entry['stationId']: entry['status'] for entry in status['station_tickets']},
                         {'kitchen': 'ready', 'bar': 'pending'})
        self.assertEqual(bar.patch(bar_url, {'status': 'preparing'}, format='json').status_code, 200)
        self.assertEqual(bar.patch(bar_url, {'status': 'ready'}, format='json').status_code, 200)
        self.assertEqual(self.client.get(url, HTTP_X_GUEST_SESSION_TOKEN=token).json()['status'], 'served')

    def test_bad_items_roll_back_and_no_bar_routes_existing_menu_to_kitchen(self):
        token = self.scan().json()['session_token']
        Item.objects.filter(pk=self.drink.pk).update(sold_out_on=self.restaurant.service_date())
        invalid = self.order_payload()
        self.assertEqual(self.ticket(token, invalid).status_code, 400)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(QrStationTicket.objects.exists())
        mismatched = self.order_payload()
        mismatched['order_items'][-1]['item'] = self.unrelated.pk
        self.assertEqual(self.ticket(token, mismatched).status_code, 400)
        scoped_menu = self.client.get(f'/api/customer/items/?restaurant_id={self.other.pk}', HTTP_X_GUEST_SESSION_TOKEN=token)
        self.assertEqual(scoped_menu.json()['results'], [])
        Item.objects.filter(pk=self.drink.pk).update(sold_out_on=None)
        Restaurant.objects.filter(pk=self.restaurant.pk).update(has_bar=False)
        accepted = self.ticket(token, self.order_payload())
        self.assertEqual(accepted.status_code, 201, accepted.data)
        self.assertEqual(list(QrStationTicket.objects.values_list('station_id', flat=True)), ['kitchen'])
        self.assertEqual(self.station(self.bar).get('/api/staff/qr/stations/').status_code, 403)

    def test_pay_before_cash_does_not_release_kitchen_before_confirmation(self):
        BrandConfig.objects.create(restaurant=self.restaurant, pay_before_order=True)
        token = self.scan().json()['session_token']
        payload = {**self.order_payload(), 'payment_method': 'cash'}
        created = self.ticket(token, payload)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.json()['status'], 'awaiting_payment')
        self.assertEqual(created.json()['payment_status'], 'pending_cash')
        self.assertEqual(self.station(self.chef).get('/api/staff/qr/stations/').json()['tickets'], [])
        self.assertEqual(self.ticket(token, payload).status_code, 200)
        self.assertEqual(Order.objects.get().payments.count(), 1)
        status = self.station(self.owner).patch(f"/owners/orders/confirm-cash/{created.json()['id']}/", {}, format='json')
        self.assertEqual(status.status_code, 200, status.data)
        self.assertEqual(len(self.station(self.chef).get('/api/staff/qr/stations/').json()['tickets']), 1)

    def test_bulk_cash_does_not_collect_another_guests_bill_at_the_same_table(self):
        first = self.scan().json()['session_token']
        second = self.scan().json()['session_token']
        order = self.ticket(first, self.order_payload()).json()['id']
        other = self.ticket(second, self.order_payload()).json()['id']
        wrong_checkout = self.client.post(f'/api/customer/create-checkout-session/{other}/', {'provider': 'cash'},
                                          format='json', HTTP_X_GUEST_SESSION_TOKEN=first)
        self.assertEqual(wrong_checkout.status_code, 404)
        wrong_summary = self.client.get(f'/api/customer/payment/bill-summary/{other}/', HTTP_X_GUEST_SESSION_TOKEN=first)
        self.assertEqual(wrong_summary.status_code, 404)
        response = self.client.post('/api/customer/create-bulk-checkout-session/', {'provider': 'cash'}, format='json',
                                    HTTP_X_GUEST_SESSION_TOKEN=first)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Order.objects.get(pk=order).payment_status, 'pending_cash')
        self.assertEqual(Order.objects.get(pk=other).payment_status, 'unpaid')
