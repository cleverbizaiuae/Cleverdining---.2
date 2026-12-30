from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from customer.models import Customer, LoyaltyTransaction
from device.models import Device, GuestSession
from order.models import Order
from restaurant.models import Restaurant


class CrmScopeAndExportTests(TestCase):
    def test_paid_guest_contact_creates_one_visit_without_export_consent(self):
        owner = User.objects.create_user(email='crm-visit@example.test', username='crm-visit', role='owner')
        venue = Restaurant.objects.create(owner=owner, resturent_name='Visit fixture', phone_number='0500016223')
        table = Device.objects.create(user=owner, restaurant=venue, table_name='Table 1')
        visit = GuestSession.objects.create(device=table, session_token='crm-audit-guest', is_private=True,
                                            contact={'name': 'Synthetic', 'phone': '5550130', 'consent': True})
        order = Order.objects.create(restaurant=venue, device=table, guest_session=visit, total_price=28)
        self.assertFalse(Customer.objects.filter(restaurant=venue).exists())
        with self.captureOnCommitCallbacks(execute=True):
            order.payment_status = 'paid'
            order.amount_paid = 28
            order.save(update_fields=['payment_status', 'amount_paid'])
            order.save(update_fields=['payment_status', 'amount_paid'])
        customer = Customer.objects.get(restaurant=venue)
        self.assertEqual(customer.total_orders, 1)
        self.assertEqual(customer.total_spent, 28)
        self.assertEqual(customer.loyalty_points, 28)
        self.assertFalse(customer.restaurant_links.get(restaurant=venue).allow_phone_export)
        self.assertEqual(LoyaltyTransaction.objects.filter(order=order).count(), 1)

    def test_restaurant_scope_and_opt_in_export(self):
        owner = User.objects.create_user(email='crm-one@example.test', username='crm-owner', role='owner')
        other = User.objects.create_user(email='crm-two@example.test', username='crm-other', role='owner')
        venue = Restaurant.objects.create(owner=owner, resturent_name='CRM fixture', phone_number='0500016221')
        other_venue = Restaurant.objects.create(owner=other, resturent_name='Other fixture', phone_number='0500016222')
        guest = Customer.objects.create(restaurant=venue, name='Synthetic Guest', phone='5550101', email='crm-guest@example.test')
        other_guest = Customer.objects.create(restaurant=other_venue, name='Unrelated Guest', phone='5550102')
        client = APIClient()
        self.assertEqual(client.get('/api/crm/customers/').status_code, 401)
        client.force_authenticate(owner)
        result = client.get('/api/crm/customers/').json()
        self.assertEqual([row['id'] for row in result], [str(guest.pk)])
        self.assertEqual(client.get(f'/api/crm/customers/{other_guest.pk}/').status_code, 404)
        self.assertEqual(client.get('/api/super/crm/customers/').status_code, 403)
        export = '/api/crm/customers/export/'
        first = client.get(export).content.decode()
        self.assertIn('Synthetic Guest', first)
        self.assertNotIn(guest.phone, first)
        self.assertNotIn(guest.email, first)
        update = client.patch(f'/api/crm/customers/{guest.pk}/', {'allowEmailExport': True}, format='json')
        self.assertEqual(update.status_code, 200, update.data)
        second = client.get(export).content.decode()
        self.assertIn(guest.email, second)
        self.assertNotIn(guest.phone, second)

    def test_game_profile_and_manager_redemption(self):
        from uuid import uuid4
        owner = User.objects.create_user(email='player-owner@example.test', username='owner', role='owner')
        venue = Restaurant.objects.create(owner=owner, resturent_name='Games', phone_number='0500016432')
        table = Device.objects.create(user=owner, restaurant=venue, table_name='Table 1', action='active')
        visit = GuestSession.objects.create(device=table, session_token='game-audit-guest', is_private=True)
        client = APIClient()
        payload = {'phone': '0500014311', 'name': 'Player', 'restaurantId': venue.pk}
        self.assertEqual(client.post('/api/customers/lookup', payload).status_code, 403)
        client.credentials(HTTP_X_GUEST_SESSION_TOKEN=visit.session_token)
        player = client.post('/api/customers/lookup', payload, format='json').json()['id']
        score = client.post('/api/game/score', dict(payload, playerName='Player', score=300), format='json')
        self.assertEqual(score.status_code, 201)
        self.assertEqual(Customer.objects.get(pk=player).restaurant_links.get().visit_count, 0)
        manager = APIClient()
        manager.force_authenticate(owner)
        leaderboard = manager.get('/api/game/leaderboard', {'restaurantId':venue.pk}).json()
        self.assertEqual(leaderboard[0]['score'], 300)
        self.assertNotIn('phone', leaderboard[0])
        self.assertNotIn('customerId', leaderboard[0])
        redemption = dict(customerId=player, points=20, requestId=str(uuid4()), description='Reward')
        self.assertEqual(client.post('/api/loyalty/redeem', redemption).status_code, 401)
        client.force_authenticate(owner)
        url = f'/api/crm/customers/{player}/'
        data = client.patch(url, dict(tagOverride='VIP', gender='Female', dietary='Nuts', profileNotes='Window')).json()
        self.assertEqual(data['tagOverride'], 'VIP')
        self.assertEqual(data['sources'], ['Game'])
        self.assertEqual(client.patch(url, dict(tagOverride='')).json()['tagOverride'], '')
        for _ in range(2):
            self.assertEqual(client.post('/api/loyalty/redeem', redemption, format='json').status_code, 200)
        self.assertEqual(Customer.objects.get(pk=player).loyalty_points, 5)
        self.assertEqual(client.post('/api/loyalty/redeem', dict(redemption, requestId=str(uuid4()))).status_code, 400)
        self.assertEqual(len(client.get(f'/api/loyalty/{player}').json()), 2)
