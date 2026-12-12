"""Give the admin role to every verified account listed in DJANGO_ADMIN_EMAILS. Runs on each deploy."""
from django.core.management.base import BaseCommand

from apps.accounts.models import User
from apps.accounts.services import apply_configured_admin, configured_admin_emails


class Command(BaseCommand):
    help = "Grant the admin role to verified accounts whose email is listed in DJANGO_ADMIN_EMAILS."

    def handle(self, **options):
        emails = configured_admin_emails()
        if not emails:
            self.stdout.write("DJANGO_ADMIN_EMAILS is not set; nothing to do.")
            return
        granted = sum(apply_configured_admin(u) for u in User.objects.filter(email__in=emails))
        self.stdout.write(f"Checked {len(emails)} administrator email(s); {granted} account(s) given the admin role.")
