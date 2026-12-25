from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("device", "0017_alter_reservation_device"),
    ]

    operations = [
        migrations.AlterField(
            model_name="device",
            name="region",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
    ]
