from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('device', '0018_alter_device_region'),
    ]

    operations = [
        migrations.AddField(
            model_name='device',
            name='capacity',
            field=models.PositiveSmallIntegerField(default=4),
        ),
        migrations.AddField(
            model_name='reservation',
            name='idempotency_key',
            field=models.CharField(blank=True, max_length=128, null=True, unique=True),
        ),
    ]
