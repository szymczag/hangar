# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.core.management.base import BaseCommand, CommandError

# Module imports
from plane.license.models import Instance, InstanceAdmin
from plane.db.models import User
from plane.utils.db_error_redaction import loggable_error


class Command(BaseCommand):
    help = "Add a new instance admin"

    def add_arguments(self, parser):
        # Positional argument
        parser.add_argument("admin_email", type=str, help="Instance Admin Email")
        parser.add_argument(
            "--allow-unverified-email",
            action="store_true",
            help=(
                "Promote the account even though its email address is not verified. Until the address "
                "is proven, its password and sessions may belong to someone else, and an instance "
                "administrator keeps them through the proof."
            ),
        )

    def handle(self, *args, **options):
        admin_email = options.get("admin_email", False)

        if not admin_email:
            raise CommandError("Please provide the email of the admin.")

        user = User.objects.filter(email=admin_email).first()
        if user is None:
            raise CommandError("User with the provided email does not exist.")

        if not user.is_email_verified:
            if not options.get("allow_unverified_email"):
                raise CommandError(
                    "The account's email address is not verified. Its owner must verify it first "
                    "(magic code, provider sign-in or password reset), or pass --allow-unverified-email "
                    "if you know who holds its password and sessions."
                )
            self.stderr.write(
                self.style.WARNING(
                    "Promoting an account whose email address is not verified: it keeps its password "
                    "and sessions when the address is proven."
                )
            )

        try:
            # Get the instance
            instance = Instance.objects.last()

            # Get or create an instance admin
            _, created = InstanceAdmin.objects.get_or_create(user=user, instance=instance, role=20)

            if not created:
                raise CommandError("The provided email is already an instance admin.")

            self.stdout.write(self.style.SUCCESS("Successfully created the admin"))
        except Exception as e:
            print(loggable_error(e))
            raise CommandError("Failed to create the instance admin.")
