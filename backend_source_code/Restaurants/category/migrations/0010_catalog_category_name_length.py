from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("category", "0009_category_menu_section")]

    operations = [
        migrations.AlterField(model_name="category", name="Category_name", field=models.CharField(max_length=120)),
        migrations.AlterField(model_name="category", name="slug", field=models.SlugField(max_length=120)),
    ]
