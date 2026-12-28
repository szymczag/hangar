# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.core.cache import cache
from django.core.management import BaseCommand

# Module imports
from plane.utils.cache import clear_cached_responses, generate_cache_key


class Command(BaseCommand):
    help = (
        "Without an option, empty the whole cache: also pending sign-in codes, running single "
        "sign-on logins and rate limits. A start of the API uses --responses."
    )

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--key", type=str, nargs="?", help="Clear one key, or one cached response by its path")
        group.add_argument("--responses", action="store_true", help="Clear only the cached API responses")

    def handle(self, *args, **options):
        try:
            if options["key"]:
                cache.delete_many([options["key"], generate_cache_key(options["key"])])
                self.stdout.write(self.style.SUCCESS(f"Cache Cleared for key: {options['key']}"))
                return

            if options["responses"]:
                clear_cached_responses()
                self.stdout.write(self.style.SUCCESS("Cached responses cleared"))
                return

            cache.clear()
            self.stdout.write(self.style.SUCCESS("Cache Cleared"))
            return
        except Exception:
            # Another ClientError occurred
            self.stdout.write(self.style.ERROR("Failed to clear cache"))
            return
