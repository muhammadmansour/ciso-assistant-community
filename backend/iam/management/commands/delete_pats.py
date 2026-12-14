"""Delete Personal Access Tokens (PATs).

Deletes the underlying Knox AuthToken of each PAT (which cascades to the
PersonalAccessToken row), so the token stops authenticating immediately.
Session tokens from normal logins are not touched.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from knox.models import AuthToken

from iam.models import PersonalAccessToken


class Command(BaseCommand):
    help = "Delete all Personal Access Tokens, optionally filtered by user email or name prefix."

    def add_arguments(self, parser):
        parser.add_argument("--email", help="Only delete PATs belonging to this user.")
        parser.add_argument("--prefix", help="Only delete PATs whose name starts with this.")
        parser.add_argument(
            "--dry-run", action="store_true", help="List matching PATs without deleting them."
        )
        parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")

    def handle(self, *args, **options):
        pats = PersonalAccessToken.objects.select_related("auth_token__user")
        if options["email"]:
            pats = pats.filter(auth_token__user__email__iexact=options["email"])
        if options["prefix"]:
            pats = pats.filter(name__startswith=options["prefix"])

        pats = list(pats.order_by("auth_token__user__email", "name"))
        if not pats:
            self.stdout.write("No matching Personal Access Tokens.")
            return

        self.stdout.write(f"{len(pats)} Personal Access Token(s) match:")
        for pat in pats:
            self.stdout.write(
                f"  - {pat.auth_token.user.email} : {pat.name} (created {pat.created:%Y-%m-%d})"
            )

        if options["dry_run"]:
            self.stdout.write("Dry run: nothing deleted.")
            return

        if not options["yes"]:
            answer = input("Delete these tokens? This cannot be undone. [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                self.stdout.write("Aborted.")
                return

        with transaction.atomic():
            AuthToken.objects.filter(
                pk__in=[pat.auth_token_id for pat in pats]
            ).delete()

        self.stdout.write(self.style.SUCCESS(f"Deleted {len(pats)} Personal Access Token(s)."))
