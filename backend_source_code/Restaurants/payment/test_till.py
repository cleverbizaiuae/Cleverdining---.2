from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from device.models import Device, GuestSession
from order.models import Order
from order.service_models import ServiceTableSession, ServiceTicket
from payment.models import Payment
from payment.till_models import TillEntry
from restaurant.models import Restaurant


class CashierTillTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(email='till-owner@example.test', username='till-owner', role='owner')
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, resturent_name='Till fixture', phone_number='0500017221')
        cls.table = Device.objects.create(user=cls.owner, restaurant=cls.restaurant, table_name='Table 2')
        cls.guest = GuestSession.objects.create(device=cls.table, session_token='till-test-guest', is_private=True)
        cls.order = Order.objects.create(restaurant=cls.restaurant, device=cls.table, guest_session=cls.guest,
                                         total_price=50, status='awaiting_payment')
        session = ServiceTableSession.objects.create(table=cls.table, opened_by=cls.owner)
        cls.ticket = ServiceTicket.objects.create(restaurant=cls.restaurant, session=session, total=50,
                                                  request_id=uuid4(), group_id=uuid4(), station_id='kitchen', guest_count=2)

    def setUp(self):
        owner = APIClient()
        owner.force_authenticate(self.owner)
        member = owner.post('/owners/chef-staff/', {
            'email': 'cashier@example.test', 'username': 'Till cashier', 'password': 'synthetic-till-password',
            'passcode': '815902', 'role': 'cashier', 'restaurant_id': self.restaurant.pk,
        }, format='json')
        self.assertEqual(member.status_code, 201, member.data)
        self.assertNotIn('passcode', member.json())
        self.assignment = ChefStaff.objects.get(pk=member.json()['id'])
        self.assertTrue(self.assignment.till_passcode)
        self.assertNotEqual(self.assignment.till_passcode, '815902')
        self.client = APIClient()
        login = self.client.post('/login/', {'email': 'cashier@example.test', 'password': 'synthetic-till-password'}, format='json')
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(login.json()['user']['restaurants'][0]['id'], self.restaurant.pk)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}")

    def post(self, portal, action, data):
        return self.client.post(f'/api/staff/cashier/{portal}/{action}/', data, format='json')

    def open(self, portal):
        result = self.post(portal, 'open', {'openingCash': '100', 'passcode': '815902'})
        self.assertEqual(result.status_code, 201, result.data)
        return result.json()['id']

    def payment(self, portal, order, amount, **fields):
        data = {'orderId': str(order.pk), 'amount': amount, 'provider': 'cash', 'cashTendered': '50', 'requestId': str(uuid4()), **fields}
        return self.post(portal, 'payment', data)

    def test_partial_table_service_cash_and_card_releases_ticket_once(self):
        self.open('ts')
        request_id = str(uuid4())
        first = self.payment('ts', self.ticket, '18', requestId=request_id)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.json()['change'], '32.00')
        retry = self.payment('ts', self.ticket, '18', requestId=request_id)
        self.assertEqual(retry.json()['id'], first.json()['id'])
        self.assertEqual(self.payment('ts', self.ticket, '19', requestId=request_id).status_code, 409)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.paid_amount, Decimal('18.00'))
        self.assertIsNone(self.ticket.sent_at)
        second = self.post('ts', 'payment', {'orderId': str(self.ticket.pk), 'amount': '32', 'provider': 'card',
                                             'reference': 'terminal receipt 1', 'requestId': str(uuid4())})
        self.assertEqual(second.status_code, 201, second.data)
        self.ticket.refresh_from_db()
        self.assertIsNotNone(self.ticket.sent_at)
        self.assertEqual(self.ticket.events.filter(action='order.sent').count(), 1)
        self.assertEqual(TillEntry.objects.count(), 2)

    def test_qr_cash_settles_the_bill_and_shift_reconciles(self):
        self.open('qr')
        first = self.payment('qr', self.order, '20')
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.json()['remaining'], '30.00')
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'partially_paid')
        self.assertEqual(self.order.status, 'awaiting_payment')
        final = self.payment('qr', self.order, '30')
        self.assertEqual(final.status_code, 201, final.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'paid')
        self.assertEqual(self.order.status, 'pending')
        self.assertEqual(Payment.objects.filter(order=self.order, status='completed').count(), 2)
        drop = self.post('qr', 'movement', {'amount': '20', 'kind': 'drop', 'note': 'Safe', 'requestId': str(uuid4())})
        self.assertEqual(drop.status_code, 201, drop.data)
        self.assertEqual(self.post('qr', 'close', {'countedCash': '125'}).status_code, 400)
        close = self.post('qr', 'close', {'countedCash': '125', 'note': 'Counted variance'})
        self.assertEqual(close.status_code, 200)
        self.assertEqual(close.json()['variance'], '-5.00')

    def test_till_lock_and_revoked_assignment(self):
        for _ in range(5):
            self.assertEqual(self.post('ts', 'open', {'openingCash': '100', 'passcode': '129900'}).status_code, 403)
        self.assertEqual(self.post('ts', 'open', {'openingCash': '100', 'passcode': '815902'}).status_code, 423)
        owner = APIClient()
        owner.force_authenticate(self.owner)
        reset = owner.patch(f'/owners/chef-staff/{self.assignment.pk}/', {'passcode': '628942'}, format='json')
        self.assertEqual(reset.status_code, 200, reset.data)
        self.assertEqual(self.post('ts', 'open', {'openingCash': '100', 'passcode': '628942'}).status_code, 201)
        self.assignment.action = 'hold'
        self.assignment.save(update_fields=['action'])
        self.assertEqual(self.client.get('/api/staff/cashier/ts/').status_code, 403)

    def test_qr_session_cash_request_uses_the_existing_payment(self):
        pending = Payment.objects.create(order=self.order, device=self.table, restaurant=self.restaurant,
                                         provider='cash', status='pending', amount=50,
                                         created_by=f'guest_bulk_cash:{self.guest.pk}')
        self.open('qr')
        result = self.payment('qr', self.order, '50')
        self.assertEqual(result.status_code, 201, result.data)
        pending.refresh_from_db()
        self.assertEqual(pending.status, 'completed')
        self.assertEqual(Payment.objects.filter(order=self.order).count(), 1)

    def test_refund_both_portals_after_close_and_replay(self):
        owner = APIClient()
        owner.force_authenticate(self.owner)
        outsider = APIClient()
        outsider.force_authenticate(User.objects.create_user(email='other@example.test', username='other', role='owner'))
        for portal, order in [('qr', self.order), ('ts', self.ticket)]:
            self.open(portal)
            receipt = self.payment(portal, order, '30').json()['id']
            self.assertEqual(self.post(portal, 'close', {'countedCash': '130'}).status_code, 200)
            self.open(portal)
            payload = {'receipt': receipt, 'reason': 'Duplicate tender'}
            request = self.post(portal, 'refund', payload).json()['id']
            self.assertEqual(self.post(portal, 'refund', payload).json()['id'], request)
            url = f'/owners/refunds/{request}/'
            self.assertEqual(self.client.post(url, {'decision': 'approved'}).status_code, 403)
            self.assertEqual(outsider.post(url, {'decision': 'approved'}).status_code, 404)
            self.assertEqual(self.post(portal, 'payout', {'id': request}).status_code, 409)
            self.assertEqual(owner.post(url, {'decision': 'approved'}).status_code, 200)
            self.assertEqual(owner.post(url, {'decision': 'approved'}).status_code, 409)
            first = self.post(portal, 'payout', {'id': request})
            self.assertEqual(first.status_code, 200, first.data)
            self.assertEqual(self.post(portal, 'payout', {'id': request}).json()['id'], first.json()['id'])
            order.refresh_from_db()
            self.assertEqual(order.amount_paid if portal == 'qr' else order.paid_amount, 0)
            state = self.client.get(f'/api/staff/cashier/{portal}/').json()
            self.assertEqual(state['shift']['expectedCash'], '70.00')
            self.assertEqual(state['lastShift']['expectedCash'], '130.00')
        self.assertEqual(Payment.objects.get(order=self.order).status, 'refunded')
        self.assertEqual(self.order.payment_status, 'unpaid')

    def test_receipt_lookup_searches_prior_entries_only_in_current_portal(self):
        self.open('ts')
        self.open('qr')
        receipt = self.payment('ts', self.ticket, '10').json()['id']
        original = TillEntry.objects.get(pk=receipt)
        TillEntry.objects.bulk_create([
            TillEntry(shift=original.shift, request_id=uuid4(), kind='cash', amount=1, table_name=f'Bar {receipt}')
            for _ in range(201)
        ])
        path = '/api/staff/cashier/ts/'
        self.assertNotIn(receipt, [r['id'] for r in self.client.get(path).json()['history']])
        self.assertEqual(self.client.get(path, {'receipt': receipt}).json()[0]['id'], receipt)
        self.assertEqual(self.client.get(path, {'receipt': 'Table 2'}).json()[0]['id'], receipt)
        self.assertEqual(self.client.get('/api/staff/cashier/qr/', {'receipt': receipt}).json(), [])

    def test_card_rejection_new_approval_and_payment_reference(self):
        self.open('ts')
        owner = APIClient()
        owner.force_authenticate(self.owner)
        receipt = self.post('ts', 'payment', {'orderId': str(self.ticket.pk), 'amount': '50', 'provider': 'card',
                                               'reference': 'terminal 1', 'requestId': str(uuid4())}).json()['id']
        for decision in ['rejected', 'approved']:
            pk = self.post('ts', 'refund', {'receipt': receipt, 'reason': 'Mistake'}).json()['id']
            self.assertEqual(owner.post(f'/owners/refunds/{pk}/', {'decision': decision}).status_code, 200)
        self.assertEqual(self.post('ts', 'payout', {'id': pk}).status_code, 400)
        self.assertEqual(self.post('ts', 'payout', {'id': pk, 'reference': 'R001'}).status_code, 200)
        self.assertEqual(self.client.get('/api/staff/cashier/ts/').json()['shift']['expectedCash'], '100.00')

    def test_equal_split_preview_rounding_and_duplicate(self):
        self.open('qr')
        data = {'mode': 'equal', 'count': 3}
        preview = self.post('qr', 'quote', dict(data, orderId=self.order.pk))
        self.assertEqual(preview.json()['amount'], '16.67')
        self.assertFalse(self.order.payments.exists())
        self.assertEqual(self.payment('qr', self.order, '16.66', **data).status_code, 409)
        for amount in ['16.67', '16.67', '16.66']:
            payload = dict(data, requestId=str(uuid4()))
            self.assertEqual(self.payment('qr', self.order, amount, **payload).status_code, 201)
            self.assertEqual(self.payment('qr', self.order, amount, **payload).status_code, 200)
            for change in [{'mode': 'custom'}, {'count': 4}]:
                self.assertEqual(self.payment('qr', self.order, amount, **{**payload, **change}).status_code, 409)
        self.order.refresh_from_db()
        self.assertEqual(self.order.bill.paid_shares_count, 3)
        self.assertEqual(self.order.amount_paid, 50)

    def test_item_split_and_last_cent(self):
        from order.models import OrderItem
        from item.models import Item
        from category.models import Category
        self.open('qr')
        cat = Category.objects.create(restaurant=self.restaurant, Category_name='Meals')
        item = Item.objects.create(restaurant=self.restaurant, category=cat, item_name='Soup', price=25)
        lines = [OrderItem.objects.create(order=self.order, item=item, price=price) for price in ['49.99', '0.01']]
        for line in lines:
            fields = dict(mode='items', lines=[line.pk])
            self.assertEqual(self.post('qr','quote',dict(fields, orderId=self.order.pk)).json()['amount'], line.price)
            result = self.payment('qr', self.order, line.price, **fields)
            self.assertEqual(result.status_code, 201, result.data)
            if line == lines[0]:
                self.order.refresh_from_db()
                self.assertEqual(self.order.payment_status, 'partially_paid')
                self.assertEqual(self.payment('qr', self.order, '0.01', **fields).status_code, 400)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'paid')

    def test_qr_discount_and_void_require_manager_and_fresh_balance(self):
        self.open('qr')
        owner = APIClient()
        owner.force_authenticate(self.owner)
        params = {'orderId': self.order.pk, 'amount': '5', 'kind': 'discount', 'reason': 'Courtesy'}
        req = self.post('qr', 'adjust', params).json()['id']
        path = f'/owners/adjustments/{req}/'
        self.assertEqual(self.client.post(path, {'decision':'approved'}).status_code, 403)
        self.assertEqual(self.payment('qr', self.order, '50').status_code, 409)
        self.assertEqual(owner.post(path, {'decision':'approved'}).status_code, 200)
        self.assertEqual(owner.post(path, {'decision':'approved'}).status_code, 409)
        self.order.refresh_from_db()
        self.assertEqual(self.order.total_price, 45)
        self.assertEqual(self.post('qr', 'adjust', params).status_code, 409)
        void = self.post('qr','adjust', dict(params, kind='void')).json()['id']
        self.assertEqual(owner.post(f'/owners/adjustments/{void}/', {'decision':'approved'}).status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'cancelled')
        self.assertEqual(self.payment('qr', self.order, '45').status_code, 409)
