from datetime import datetime, timezone
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from device.models import Device
from order.models import Order
from order.service_models import ServiceTableSession, ServiceTicket
from restaurant.models import Restaurant


class LocationPerformanceTests(TestCase):
    def test_local_order_date_and_owner_scope_across_portals(self):
        owner = User.objects.create_user(email='reports@example.test', username='reports', role='owner')
        unrelated = User.objects.create_user(email='other@example.test', username='other', role='owner')
        first = Restaurant.objects.create(owner=owner, resturent_name='First', phone_number='0500007310')
        Restaurant.objects.create(owner=owner, resturent_name='Second', phone_number='0500007311', currency='GBP')
        outside = Restaurant.objects.create(owner=unrelated, resturent_name='Outside', phone_number='0500007312')
        table = Device.objects.create(user=owner, restaurant=first, table_name='Table 1')
        visit = ServiceTableSession.objects.create(table=table, opened_by=owner)
        group = uuid4()
        local_next_day = datetime(2030, 3, 13, 21, 0, tzinfo=timezone.utc)
        qr = Order.objects.create(restaurant=first, device=table, total_price=40, amount_paid=20, payment_status='partially_paid')
        Order.objects.filter(pk=qr.pk).update(created_time=local_next_day)
        for station in ('kitchen', 'bar'):
            ticket = ServiceTicket.objects.create(restaurant=first, session=visit, request_id=uuid4(), group_id=group,
                                                  station_id=station, guest_count=2, total=25, paid_amount=25)
            ServiceTicket.objects.filter(pk=ticket.pk).update(created_at=local_next_day)
        client = APIClient()
        client.force_authenticate(owner)
        path = '/owners/location-performance/'
        result = client.get(path, {'start': '2030-03-14', 'end': '2030-03-14'}).json()
        self.assertEqual([row['name'] for row in result], ['First', 'Second'])
        self.assertEqual(result[0]['paid'], '70.00')
        self.assertEqual(result[0]['orders'], 2)
        self.assertEqual(result[1]['currency'], 'GBP')
        self.assertEqual(client.get(path, {'start': '2030-03-14', 'end': '2030-03-14', 'locationId': outside.pk}).json(), [])
        self.assertEqual(client.get(path, {'start': '2030-03-13', 'end': '2030-03-13'}).json()[0]['orders'], 0)
        self.assertIn('First,AED,70.00,2,0', client.get(path, {
            'start': '2030-03-14', 'end': '2030-03-14', 'download': 'csv',
        }).content.decode())
