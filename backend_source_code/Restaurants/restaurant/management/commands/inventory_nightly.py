from django.core.management.base import BaseCommand

from restaurant.inventory_models import InventoryMaterial
from restaurant.inventory_tracking import reconcile
from restaurant.models import Restaurant


class Command(BaseCommand):
    help = 'Check stored stock against its history and deduct paid orders that were missed. Run once a night.'

    def add_arguments(self, parser):
        parser.add_argument('--restaurant', type=int, help='Check one restaurant only.')

    def handle(self, *args, **options):
        restaurants = Restaurant.objects.filter(pk__in=InventoryMaterial.objects.values('restaurant_id'))
        if options['restaurant']:
            restaurants = restaurants.filter(pk=options['restaurant'])
        failed = 0
        for restaurant in restaurants:
            try:
                result = reconcile(restaurant)
            except Exception as failure:
                failed += 1
                self.stderr.write(f'Restaurant {restaurant.pk}: check failed ({failure})')
                continue
            self.stdout.write(f'Restaurant {restaurant.pk}: {result.materials_checked} materials, '
                              f'{len(result.mismatches)} mismatches, {result.recovered_orders} orders recovered')
        if failed:
            raise SystemExit(1)
