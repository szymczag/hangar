# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Clear the per-account sign-in budgets of one email (FORK.md).

The recovery path when a budget is spent, most importantly for the God Mode
console: ``python manage.py clear_signin_budget admin@example.com --scope admin``.
It computes the same keyed hash the API uses, so it must run with the API's
``SECRET_KEY``, and deletes only that email's keys.

``--scope session`` clears the in-session password budget of the account with
that email (or of ``--user-id``), which is keyed on the account rather than the
email; ``--scope all`` clears it too when the email names an account.

It refuses to run without ``SECRET_KEY`` in its environment: the settings would
fall back to a random key, every hash would differ from the API's, and nothing
would be cleared.
"""

# Python imports
import os
import uuid

# Django imports
from django.core.management.base import BaseCommand, CommandError

# Module imports
from plane.authentication import account_throttle
from plane.db.models import User

# scope -> the per-email budgets it clears; "session" and "all" also clear the
# account's in-session budget.
SCOPES = {
    "account": ("account",),
    "magic": ("magic",),
    "admin": ("admin",),
    "reset": ("reset",),
    "session": (),
    "all": tuple(account_throttle.BUDGETS),
}
SESSION_SCOPES = {"session", "all"}


class Command(BaseCommand):
    help = "Clear the per-account sign-in budgets of one email address."

    def add_arguments(self, parser):
        parser.add_argument("email", nargs="?", help="The email address whose budgets to clear")
        parser.add_argument(
            "--scope",
            choices=sorted(SCOPES),
            default="all",
            help=(
                "account: password sign-in and sign-up; magic: magic codes; "
                "admin: God Mode sign-in; reset: forgotten-password requests; "
                "session: in-session password confirmations of that account; "
                "all (default): every budget"
            ),
        )
        parser.add_argument(
            "--user-id",
            help="With --scope session, instead of the email: the account id",
        )

    def _session_user_id(self, email, user_id):
        if user_id:
            try:
                return str(uuid.UUID(user_id))
            except ValueError as error:
                raise CommandError("--user-id is not an account id") from error
        normalised = account_throttle.normalise_identifier(email)
        user = User.objects.filter(email=normalised).only("id").first()
        return str(user.id) if user else None

    def handle(self, *args, **options):
        if not os.environ.get("SECRET_KEY"):
            raise CommandError(
                "SECRET_KEY is not set in this environment. Run the command with the "
                "API's environment, so it hashes the email with the API's SECRET_KEY."
            )
        email, user_id, scope = options["email"], options["user_id"], options["scope"]
        if email and user_id:
            raise CommandError("Give the account's email address or --user-id, not both.")
        if user_id and scope != "session":
            raise CommandError("--user-id is only used with --scope session")
        if not email and not user_id:
            raise CommandError("Give the account's email address (or --user-id with --scope session).")

        cleared = 0
        if SCOPES[scope]:
            try:
                cleared += account_throttle.clear(email, SCOPES[scope])
            except ValueError as error:
                raise CommandError(str(error)) from error
        if scope in SESSION_SCOPES:
            if not user_id and account_throttle.account_ident(email) is None:
                raise CommandError("not a valid email address")
            target = self._session_user_id(email, user_id)
            if target is None and scope == "session":
                raise CommandError("No account has this email address.")
            if target is not None:
                cleared += account_throttle.clear_session_password(target)

        if cleared == 0:
            # Names the kind of input, never its value.
            if user_id:
                self.stdout.write(f"No budget found for this account id ({scope}). Nothing was cleared: check the id.")
            else:
                self.stdout.write(
                    f"No budget found for this email under this SECRET_KEY ({scope}). "
                    "Nothing was cleared: check the address and that this is the API's SECRET_KEY."
                )
            return
        self.stdout.write(f"Cleared {cleared} sign-in budget(s) ({scope}).")
