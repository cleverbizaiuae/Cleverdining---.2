"""Close off Super Admin accounts whose password has been published.

Runs at every start. Earlier versions of this repository shipped the Super
Admin password in the code, so any account still using one of those passwords
is open to anybody. This gives it the password in SUPER_ADMIN_PASSWORD, or
blocks password sign-in until one is supplied. A password chosen later by the
Super Admin is never overwritten.
"""
import os

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User

# Already public in the repository's history. Listed so they can be refused.
PUBLISHED_PASSWORDS = ("password123", "Pass@123")
DEFAULT_EMAIL = "admin@cleverbiz.ai"
MIN_LENGTH = 12


class Command(BaseCommand):
    help = "Replace or disable published Super Admin passwords"

    def handle(self, *args, **options):
        password = os.environ.get("SUPER_ADMIN_PASSWORD", "")
        email = os.environ.get("SUPER_ADMIN_EMAIL", "").strip() or DEFAULT_EMAIL
        if password and (len(password) < MIN_LENGTH or password in PUBLISHED_PASSWORDS):
            self.stderr.write(
                f"SUPER_ADMIN_PASSWORD was ignored: use at least {MIN_LENGTH} characters that were never published."
            )
            password = ""

        with transaction.atomic():
            for admin in User.objects.select_for_update().filter(is_superuser=True):
                if any(admin.check_password(value) for value in PUBLISHED_PASSWORDS):
                    admin.set_unusable_password()
                    admin.save(update_fields=["password"])
                    self.stdout.write(f"Published password removed from Super Admin account {admin.pk}.")

            if not password:
                return
            admin = User.objects.select_for_update().filter(email__iexact=email).order_by("-is_superuser", "pk").first()
            if admin is None:
                username = email if User.objects.filter(username="admin").exists() else "admin"
                admin = User(email=email, username=username)
                admin.set_unusable_password()
            elif not admin.is_superuser:
                self.stderr.write("SUPER_ADMIN_EMAIL belongs to an ordinary account, so nothing was changed.")
                return
            if admin.has_usable_password():
                return
            admin.role = "admin"
            admin.is_staff = admin.is_superuser = admin.is_active = True
            admin.set_password(password)
            admin.save()
            self.stdout.write(f"Super Admin account {admin.pk} now uses SUPER_ADMIN_PASSWORD.")
