from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('device', '0020_alter_device_region'),
    ]

    operations = [
        migrations.AddField(
            model_name='reservation',
            name='idempotency_key',
            field=models.CharField(blank=True, max_length=128, null=True, unique=True),
        ),
    ]
