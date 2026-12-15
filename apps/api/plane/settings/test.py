# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Test Settings"""

import os
from urllib.parse import urlparse, urlunparse

from django.core.exceptions import ImproperlyConfigured

from .common import *  # noqa

DEBUG = True

# Send it in a dummy outbox
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

INSTALLED_APPS.append(  # noqa
    "plane.tests"
)


# pytest-xdist workers (gw0, gw1, ...) share one Redis server. Tests clear the
# cache and count rate-limit budgets under fixed keys, so each worker gets its
# own database: gwN uses database N + 1 and a serial run keeps the URL as is.
# The default server has 16 databases, which allows up to 15 workers.
REDIS_DATABASES = 16


def xdist_redis_url(url, worker):
    if not url or not worker.startswith("gw"):
        return url
    database = int(worker[2:]) + 1
    if database >= REDIS_DATABASES:
        raise ImproperlyConfigured(
            f"xdist worker {worker} needs Redis database {database}, but the server has "
            f"{REDIS_DATABASES} (0-{REDIS_DATABASES - 1}); lower -n or raise Valkey `databases`"
        )
    return urlunparse(urlparse(url)._replace(path=f"/{database}"))


REDIS_URL = xdist_redis_url(REDIS_URL, os.environ.get("PYTEST_XDIST_WORKER", ""))  # noqa: F405
CACHES = {**CACHES, "default": {**CACHES["default"], "LOCATION": REDIS_URL}}  # noqa: F405
