from django.core.management.base import BaseCommand

from restaurant.inventory_access import Tracking, sync_tracking
from restaurant.inventory_email import send_digest
from restaurant.inventory_models import InventorySettings
from restaurant.inventory_tracking import reconcile_if_due


class Command(BaseCommand):
    help = ('Send the daily stock alert emails that are due, and run the daily stock check if it has not run yet. '
            'Run every 15 minutes.')

    def handle(self, *args, **options):
        failed = 0
        for policy in InventorySettings.objects.filter(tracking_status=Tracking.ACTIVE).select_related('restaurant'):
            restaurant = policy.restaurant
            try:
                # Ends an expired trial or licence at its own time, even when nobody opens the app.
                policy = sync_tracking(restaurant)
                if policy.tracking_status != Tracking.ACTIVE:
                    self.stdout.write(f'Restaurant {restaurant.pk}: tracking paused')
                    continue
                reconcile_if_due(restaurant)
                if send_digest(restaurant, policy):
                    self.stdout.write(f'Restaurant {restaurant.pk}: alert email sent')
            except Exception as failure:
                failed += 1
                self.stderr.write(f'Restaurant {restaurant.pk}: failed ({failure})')
        if failed:
            raise SystemExit(1)
