from django.db import migrations
from django.db.models import F


def forwards(apps, schema_editor):
    """Mark orders that were already paid, so a later save cannot look like a new payment."""
    apps.get_model('order', 'Order').objects.filter(payment_status='paid').update(paid_at=F('updated_time'))
    apps.get_model('order', 'ServiceTicket').objects.filter(total__gt=0, paid_amount__gte=F('total')).update(paid_at=F('updated_at'))


class Migration(migrations.Migration):

    dependencies = [('order', '0022_inventory_accuracy')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
