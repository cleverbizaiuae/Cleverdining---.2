from django.db import migrations
from django.db.models import F, Max, Sum

RENAMED = {
    'recipe_usage': 'sale', 'recipe_return': 'restore', 'recipe_waste': 'waste', 'usage': 'use',
    'count_correction': 'count-adjustment', 'opening_stock': 'opening-count',
}
ADDED_ALERTS = ['needs_recipe', 'high_variance', 'count_due', 'unpaid_orders']
REMOVED_ALERTS = {'price_rise', 'usage_spike', 'waste_summary'}


def forwards(apps, schema_editor):
    model = lambda name: apps.get_model('restaurant', name)  # noqa: E731
    model('OperationsPackage').objects.filter(key='Growth').update(includes_inventory=True)

    movements = model('InventoryMovement').objects
    # Received deliveries were stored as opening stock when they came from the Add stock form.
    movements.filter(movement_type='opening_stock', reason='Delivery received').update(movement_type='delivery')
    for old, new in RENAMED.items():
        movements.filter(movement_type=old).update(movement_type=new)
    movements.filter(movement_type='use', reason='Staff meal').update(movement_type='waste')
    movements.filter(movement_type='use', reason='Complimentary').update(movement_type='comp')

    Batch = model('InventoryBatch')
    for material in model('InventoryMaterial').objects.all().iterator():
        priced = Batch.objects.filter(material=material, unit_cost__isnull=False)
        left = priced.filter(quantity_remaining__gt=0).aggregate(
            quantity=Sum('quantity_remaining'), value=Sum(F('quantity_remaining') * F('unit_cost')))
        latest = priced.order_by('-purchase_date', '-created_at').first()
        if left['quantity']:
            material.unit_cost = left['value'] / left['quantity']
        elif latest:
            material.unit_cost = latest.unit_cost
        material.last_purchase_date = Batch.objects.filter(
            material=material, purchase_line__isnull=False).aggregate(last=Max('purchase_date'))['last']
        material.save(update_fields=['unit_cost', 'last_purchase_date'])

    # Every restaurant starts with tracking off and goes through the go-live steps once.
    for policy in model('InventorySettings').objects.exclude(config={}):
        chosen = [kind for kind in policy.config.get('alertTypes', []) if kind not in REMOVED_ALERTS]
        if 'alertTypes' in policy.config:
            policy.config['alertTypes'] = chosen + ADDED_ALERTS
            policy.save(update_fields=['config'])


class Migration(migrations.Migration):

    dependencies = [('restaurant', '0032_inventory_accuracy')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
