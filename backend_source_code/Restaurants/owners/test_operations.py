from datetime import date
from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIClient
from accounts.models import User
from restaurant.models import Restaurant, OperationsLicence
from owners.operations import term_end


class OperationsTests(TestCase):
    def setUp(self):
        self.admin = APIClient()
        self.admin.force_authenticate(User.objects.create_user(email='admin@test.test', username='a', role='admin',
                                                                is_superuser=True, is_staff=True))
        self.owner = User.objects.create_user(email='owner@test.test', username='o', role='owner')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.location = Restaurant.objects.create(resturent_name='First', phone_number='123456789', owner=self.owner)
        self.base = '/owners/administration/'

    def test_package_guard_and_dates(self):
        self.assertEqual(self.client.get(self.base).status_code, 403)
        self.assertEqual(APIClient().get(self.base).status_code, 401)
        package = self.admin.get(self.base).json()['packages'][0]
        package['name'] = 'Essential'
        self.assertEqual(self.admin.put(self.base + 'packages/Starter/', package, format='json').status_code, 200)
        self.assertEqual(self.admin.get(self.base).json()['packages'][0]['name'], 'Essential')
        self.assertEqual(term_end(date(2024, 2, 29), 12), date(2025, 2, 28))
        url = self.base + f'licences/{self.location.pk}/'
        data = dict(start='2024-02-29', end='2099-02-28', term=12, due='2025-02-28', amount='100', frequency='annual')
        inv = f'/api/staff/inventory/materials/?restaurantId={self.location.pk}'
        for package, status in [('Starter', 403), ('Growth', 200), ('Starter', 403), ('Growth', 200)]:
            result = self.admin.put(url, dict(data, package=package), format='json')
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(self.client.get(inv).status_code, status)
        self.assertEqual(OperationsLicence.objects.count(), 1)
        OperationsLicence.objects.update(end=date(2025, 2, 28))
        for day, status in [(date(2025, 1, 1), 'active'), (date(2025, 2, 28), 'expiring_soon'), (date(2025, 3, 1), 'expired')]:
            with patch.object(Restaurant, 'service_date', return_value=day):
                row = self.client.get('/owners/group/').json()['locations'][0]
                self.assertEqual(row['status'], status)
                self.assertEqual(row['overdue'], status == 'expired')

    def test_group_scope_and_provisioning(self):
        url = '/owners/group/'
        data = dict(name='West', address='Station Street', phone='123456788', region='UK', mode='both')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.admin.put(self.base + f'groups/{self.owner.pk}/', {'name': 'Group', 'enabled': True}).status_code, 200)
        self.assertEqual(self.client.patch(url, {'name': 'New group', 'color': '#123ABC'}).status_code, 200)
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 201, response.data)
        location = Restaurant.objects.get(pk=response.json()['id'])
        self.assertEqual(location.currency, 'GBP')
        self.assertEqual(location.brand_config.primary_color, '#123ABC')
        self.assertTrue(location.categories.exists())
        self.assertEqual(self.client.post(url, data).status_code, 400)
        self.assertEqual(self.client.post(url+'team/', {}).status_code, 409)
        self.assertEqual(self.client.patch(url+'team/1/', {}).status_code, 409)
        self.assertEqual(self.client.delete(url+'team/1/').status_code, 409)
        other = User.objects.create_user(email='another@test.test', username='another', role='owner')
        foreign = Restaurant.objects.create(owner=other, resturent_name='Not ours', phone_number='012345678')
        self.assertEqual(self.client.patch(url+f'locations/{foreign.pk}/', data).status_code, 404)
        self.assertEqual(len(self.client.get(url).json()['locations']), 2)
        path = url+f'locations/{location.pk}/'
        self.assertEqual(self.client.patch(path, dict(data, name='East')).status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.delete(url+f'locations/{self.location.pk}/').status_code, 409)

    def test_group_locations_support_every_region(self):
        url = '/owners/group/'
        self.admin.put(self.base + f'groups/{self.owner.pk}/', {'name': 'Group', 'enabled': True})
        for number, (region, currency) in enumerate([('IE', 'EUR'), ('GH', 'GHS')]):
            data = dict(name=region, address='Main Street', phone=f'12345670{number}', region=region, mode='qr')
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, 201, response.data)
            location = Restaurant.objects.get(pk=response.json()['id'])
            self.assertEqual((location.region, location.currency), (region, currency))
            path = f'{url}locations/{location.pk}/'
            self.assertEqual(self.client.patch(path, dict(data, name=f'{region} renamed')).status_code, 200)

    def test_contact_is_validated_and_clearable(self):
        url = self.base+'settings/contact/'
        self.assertEqual(self.admin.put(url, {'whatsappNumber':'invalid'}).status_code, 400)
        self.assertEqual(self.admin.put(url, {'whatsappNumber':'+44 (123) 456-789'}).status_code, 200)
        self.assertEqual(APIClient().get('/api/table-service/contact').json()['whatsappUrl'], 'https://wa.me/44123456789')
        self.assertEqual(self.admin.put(url, {'whatsappNumber':''}, format='json').status_code, 200)
        self.assertEqual(self.admin.get(self.base).json()['contact']['whatsappNumber'], '')
