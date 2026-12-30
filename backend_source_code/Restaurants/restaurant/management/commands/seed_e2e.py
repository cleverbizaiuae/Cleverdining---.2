import os
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from accounts.models import User
from core.demo_restaurant import PASSWORD, build_restaurant


class Command(BaseCommand):
    help = "Fill a throwaway local database with a made-up restaurant for the browser tests. Erases that database."

    def handle(self, *args, **options):
        if connection.vendor != "sqlite" or not os.environ.get("SQLITE_PATH"):
            raise CommandError("Set USE_SQLITE=1 and SQLITE_PATH to a throwaway file first: this erases the database.")
        # A new file, not a flush: some reference data only comes from migrations.
        database = Path(connection.settings_dict["NAME"])
        connection.close()
        database.parent.mkdir(parents=True, exist_ok=True)
        database.unlink(missing_ok=True)
        call_command("migrate", verbosity=0)
        with transaction.atomic():
            demo = build_restaurant("bistro")
            # Each browser test adds a table of its own.
            demo.restaurant.table_count = 500
            demo.restaurant.save()
            build_restaurant("rival", phone="+971500100002")
            User.objects.create_superuser(
                username="Platform admin", email="superadmin@platform.test", password=PASSWORD, role="admin",
            )
        self.stdout.write(f"Ready: {demo.restaurant}")
