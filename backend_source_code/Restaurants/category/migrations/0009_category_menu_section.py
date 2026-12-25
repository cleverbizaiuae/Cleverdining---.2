from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("category", "0008_category_display_order")]

    operations = [
        migrations.AddField(
            model_name="category",
            name="menu_section",
            field=models.CharField(max_length=4, choices=[("menu", "Menu"), ("bar", "Bar")], default="menu"),
        ),
    ]
