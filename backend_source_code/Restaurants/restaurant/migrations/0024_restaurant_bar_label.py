from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("restaurant", "0023_restaurant_has_bar")]

    operations = [
        migrations.AddField(
            model_name="restaurant", name="bar_label", field=models.CharField(default="Bar", max_length=40),
        ),
    ]
