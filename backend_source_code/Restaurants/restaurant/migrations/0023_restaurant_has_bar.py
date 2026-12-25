from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("restaurant", "0022_brandconfig_pay_before_order")]

    operations = [
        migrations.AddField(
            model_name="restaurant",
            name="has_bar",
            field=models.BooleanField(default=False),
        ),
    ]
