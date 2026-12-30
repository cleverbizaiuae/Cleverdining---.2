from django.db import migrations, models


def copy_catalog_sections_to_stations(apps, schema_editor):
    Item = apps.get_model("item", "Item")
    Item.objects.using(schema_editor.connection.alias).filter(category__menu_section="bar").update(station_id="bar")


class Migration(migrations.Migration):
    dependencies = [("category", "0009_category_menu_section"), ("item", "0013_seed_pranay_menu_by_account_identity")]

    operations = [
        migrations.AddField(
            model_name="item", name="station_id",
            field=models.CharField(choices=[("kitchen", "Kitchen"), ("bar", "Bar")], default="kitchen", max_length=7),
        ),
        migrations.AddField(model_name="item", name="is_alcoholic", field=models.BooleanField(default=False)),
        migrations.AddField(
            model_name="item", name="double_upgrade_price", field=models.DecimalField(decimal_places=2, default=0, max_digits=8),
        ),
        migrations.AddField(model_name="item", name="sold_out_on", field=models.DateField(blank=True, null=True)),
        migrations.RunPython(copy_catalog_sections_to_stations, migrations.RunPython.noop),
    ]
