# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Clear the per-account sign-in budgets of one email (FORK.md).

The recovery path when a budget is spent, most importantly for the God Mode
console: ``python manage.py clear_signin_budget admin@example.com --scope admin``.
It computes the same keyed hash the API uses, so it must run with the API's
``SECRET_KEY``, and deletes only that email's keys.
"""

# Django imports
from django.core.management.base import BaseCommand, CommandError

# Module imports
from plane.authentication import account_throttle

SCOPES = {
    "account": ("account",),
    "magic": ("magic",),
    "admin": ("admin",),
    "all": tuple(account_throttle.BUDGETS),
}


class Command(BaseCommand):
    help = "Clear the per-account sign-in budgets of one email address."

    def add_arguments(self, parser):
        parser.add_argument("email", help="The email address whose budgets to clear")
        parser.add_argument(
            "--scope",
            choices=sorted(SCOPES),
            default="all",
            help=(
                "account: password sign-in and sign-up; magic: magic codes; "
                "admin: God Mode sign-in; all (default): every budget"
            ),
        )

    def handle(self, *args, **options):
        try:
            cleared = account_throttle.clear(options["email"], SCOPES[options["scope"]])
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Cleared {cleared} sign-in budget(s) ({options['scope']}).")
