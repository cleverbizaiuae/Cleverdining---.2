"""Free trials, the daily alert email, AI photos and the smaller additions."""
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from order.service_models import ServiceTicketLine
from .inventory_access import module_active, settings_for
from .inventory_models import InventoryDeduction, InventoryMaterial, InventoryMovement, InventorySettings, InventoryTrackingPause
from .inventory_stock import line_movement
from .models import AdministrationEvent, Restaurant
from .test_inventory_accuracy import Fixture

MAIL = 'django.core.mail.backends.locmem.EmailBackend'


class TrialTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        self.ok(self.licence(package='Starter'))

    def trial(self, days=14, reason='Pilot', role='admin'):
        end = None if days is None else str(self.place.service_date() + timedelta(days=days))
        return self.api(role).put(f'/owners/administration/trials/{self.place.pk}/', {'end': end, 'reason': reason}, format='json')

    def active(self):
        return module_active(Restaurant.objects.get(pk=self.place.pk))

    def test_trial_opens_the_module_and_is_audited(self):
        self.assertFalse(self.active())
        self.ok(self.trial())
        self.assertTrue(self.active())
        self.ok(self.api().get(self.url('overview')))
        event = AdministrationEvent.objects.latest('pk')
        self.assertEqual((event.actor, event.after['trial_reason']), (self.admin, 'Pilot'))
        row = self.ok(self.api('admin').get('/owners/administration/'))['licences'][0]
        self.assertEqual((row['includesInventory'], row['trial'], row['trialReason']), (False, True, 'Pilot'))
        self.assertEqual(self.ok(self.api().get(self.url('overview')))['tracking']['trialEndsOn'], str(self.place.service_date() + timedelta(days=14)))
        self.ok(self.trial(None, 'Not needed'))
        self.assertFalse(self.active())
        self.assertEqual(self.api().get(self.url('overview')).status_code, 403)

    def test_trial_limits_and_permissions(self):
        for days, reason in ((91, 'Pilot'), (-1, 'Pilot'), (14, '')):
            self.assertEqual(self.trial(days, reason).status_code, 400, (days, reason))
        for role in ('owner', 'manager', 'chef'):
            self.assertIn(self.trial(role=role).status_code, (403, 404), role)
        self.ok(self.licence(package='Growth'))
        self.assertEqual(self.trial().status_code, 400)
        self.assertIsNone(InventorySettings.objects.get(restaurant=self.place).trial_ends_on)

    def test_expired_trial_pauses_tracking_and_keeps_the_records(self):
        self.ok(self.trial())
        self.start()
        InventorySettings.objects.filter(restaurant=self.place).update(trial_ends_on=self.place.service_date() - timedelta(days=1))
        self.assertFalse(self.active())
        self.assertEqual(self.api().get(self.url('overview')).status_code, 403)
        call_command('inventory_alerts', stdout=StringIO())
        self.assertEqual(settings_for(self.place).tracking_status, 'paused')
        self.assertEqual(InventoryTrackingPause.objects.filter(restaurant=self.place, resumed_at=None).get().reason, 'Trial ended')
        self.assertTrue(InventoryMaterial.objects.filter(restaurant=self.place).exists())

    def test_trial_does_not_come_back_after_an_upgrade_and_downgrade(self):
        self.ok(self.trial())
        self.ok(self.licence(package='Growth'))
        self.ok(self.licence(package='Starter'))
        self.assertFalse(self.active())


@override_settings(EMAIL_BACKEND=MAIL, DEFAULT_FROM_EMAIL='alerts@test.local')
class DigestTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        self.start()
        cache.clear()
        self.ok(self.api().put(self.url('settings'), {'alertEmails': ['a@accuracy.test', 'b@accuracy.test'], 'digestTime': '00:00'}, format='json'))
        InventoryMaterial.objects.filter(pk=self.fish.pk).update(minimum_quantity=99999)

    def run_job(self):
        call_command('inventory_alerts', stdout=StringIO(), stderr=StringIO())

    def test_one_email_a_day_with_hidden_recipients(self):
        self.run_job()
        self.run_job()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual((message.to, message.bcc), ([], ['a@accuracy.test', 'b@accuracy.test']))
        self.assertIn('Fish', message.body)
        InventorySettings.objects.update(digest_sent_on=timezone.localdate() - timedelta(days=3))
        self.run_job()
        self.assertEqual(len(mail.outbox), 2)

    def test_using_the_app_sends_it_without_a_scheduler(self):
        self.ok(self.api('chef').get(self.url('alerts')))
        self.ok(self.api().get(self.url('overview')))
        self.assertEqual(len(mail.outbox), 1)

    def test_nothing_is_sent_early_without_alerts_or_when_paused(self):
        with patch('restaurant.inventory_email.timezone.localtime', return_value=timezone.now().replace(hour=8)):
            self.ok(self.api().put(self.url('settings'), {'digestTime': '09:00'}, format='json'))
            self.run_job()
        self.ok(self.api().put(self.url('settings'), {'digestTime': '00:00'}, format='json'))
        self.ok(self.licence(package='Starter'))
        self.run_job()
        self.assertEqual(mail.outbox, [])

    def test_a_failed_email_is_tried_again(self):
        with patch('restaurant.inventory_email.EmailMessage.send', side_effect=OSError('down')), \
                patch('restaurant.inventory_email.logger.exception') as logged:
            self.run_job()
        logged.assert_called_once()
        self.assertIsNone(settings_for(self.place).digest_sent_on)
        self.run_job()
        self.assertEqual(len(mail.outbox), 1)

    def test_settings_say_whether_email_is_connected(self):
        self.assertEqual(self.ok(self.api().get(self.url('settings')))['emailStatus'], 'connected')
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend'):
            self.assertEqual(self.ok(self.api().get(self.url('settings')))['emailStatus'], 'not_connected')
            self.run_job()
        self.assertEqual(mail.outbox, [])


class PhotoTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        cache.clear()

    def make(self, role='manager', **data):
        return self.api(role).post(self.url('image-generation'), {'kind': 'recipe', 'name': 'Fish and rice', **data}, format='json')

    @override_settings(OPENAI_API_KEY=None)
    def test_not_connected(self):
        self.assertEqual(self.ok(self.api().get(self.url('image-generation'))), {'enabled': False})
        self.assertEqual(self.make().status_code, 503)

    @override_settings(OPENAI_API_KEY='test-key', OPENAI_IMAGE_MODEL='test-model')
    def test_photo_roles_and_failures(self):
        good = Mock(**{'json.return_value': {'data': [{'b64_json': 'QUJD'}]}, 'raise_for_status.return_value': None})
        with patch('restaurant.inventory_photos.requests.post', return_value=good) as call:
            self.assertEqual(self.ok(self.make(), 201), {'image': 'data:image/webp;base64,QUJD'})
            self.assertEqual(call.call_args.kwargs['json']['model'], 'test-model')
            self.assertIn('Fish and rice', call.call_args.kwargs['json']['prompt'])
            self.assertEqual(self.make('chef').status_code, 403)
            self.assertEqual(self.make(name='').status_code, 400)
            self.assertEqual(call.call_count, 1)
        with patch('restaurant.inventory_photos.requests.post', side_effect=requests.Timeout):
            self.assertEqual(self.make().status_code, 502)
        self.ok(self.licence(package='Starter'))
        self.assertEqual(self.make().status_code, 403)


class SmallerTests(Fixture, TestCase):
    def setUp(self):
        self.build()
        self.start()

    def test_a_full_discount_counts_as_complimentary(self):
        ticket = self.send([(self.dish, 1, {})])
        line = ServiceTicketLine.objects.get(ticket_id=ticket['orderId'])
        line.price = 0
        self.assertEqual(line_movement(line), (InventoryMovement.Type.COMP, '100% discount'))
        self.assertFalse(InventoryDeduction.objects.exists())

    def test_count_due_and_cost_date(self):
        InventoryMaterial.objects.filter(pk=self.fish.pk).update(last_counted_at=timezone.now() - timedelta(days=2), count_frequency='daily',
                                                                 last_purchase_date=self.place.service_date())
        rows = {row['name']: row for row in self.ok(self.api().get(self.url('materials')))}
        self.assertEqual((rows['Fish']['countDue'], rows['Rice']['countDue']), (True, False))
        recipe = next(row for row in self.ok(self.api().get('/api/staff/recipes/')) if row['name'] == 'Fish and rice')
        self.assertIn('costDate', recipe)
