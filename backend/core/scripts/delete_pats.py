"""Poetry entry point: delete Personal Access Tokens (see `manage.py delete_pats --help`)."""

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ciso_assistant.settings")

    from django.core.management import execute_from_command_line

    execute_from_command_line(["manage.py", "delete_pats", *sys.argv[1:]])
