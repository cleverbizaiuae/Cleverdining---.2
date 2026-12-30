from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("restaurant", "0024_restaurant_region_ireland_ghana")]

    operations = [
        migrations.AddField(
            model_name="restaurant",
            name="has_bar",
            field=models.BooleanField(default=False),
        ),
    ]
