# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Development settings"""

import os

from .common import *  # noqa

DEBUG = os.environ.get("DEBUG", "1") == "1"

# Fork (see FORK.md row 226): the development front ends on localhost may call
# the API with credentials when DEBUG is on and CORS_ALLOWED_ORIGINS is empty.
# The only settings module that sets an origin pattern; never every origin.
CORS_ALLOWED_ORIGIN_REGEXES = (  # noqa: F405
    list(LOCAL_DEVELOPMENT_CORS_ORIGIN_REGEXES) if DEBUG and not cors_allowed_origins else []  # noqa: F405
)

# Debug Toolbar settings (set DEBUG=0 to skip its per-request SQL/panel instrumentation)
if DEBUG:
    INSTALLED_APPS += ("debug_toolbar",)  # noqa
    MIDDLEWARE += ("debug_toolbar.middleware.DebugToolbarMiddleware",)  # noqa

    DEBUG_TOOLBAR_PATCH_SETTINGS = False

# Only show emails in console don't send it to smtp
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,  # noqa
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

INTERNAL_IPS = ("127.0.0.1",)

MEDIA_URL = "/uploads/"
MEDIA_ROOT = os.path.join(BASE_DIR, "uploads")  # noqa

LOG_DIR = os.path.join(BASE_DIR, "logs")  # noqa

if not os.path.exists(LOG_DIR):
    os.makedirs(LOG_DIR)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": True,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "fmt": "%(levelname)s %(asctime)s %(module)s %(name)s %(message)s",
        },
    },
    # Fork (see FORK.md): database errors are logged by type and object names;
    # their message and DETAIL quote row values (plane/utils/db_error_redaction.py).
    "filters": {
        "redact_database_errors": {"()": "plane.utils.db_error_redaction.RedactDatabaseErrorFilter"},
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["redact_database_errors"],
        }
    },
    # Fork (see FORK.md): every logger not named below (a module's
    # getLogger(__name__), a library) reaches the filtered console handler
    # instead of Python's unfiltered last-resort handler. The named loggers
    # do not propagate, so nothing is written twice.
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "plane.api.request": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.api": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "plane.worker": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "plane.exception": {
            "level": "ERROR",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.external": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.authentication": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.migrations": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.security": {"level": "INFO", "handlers": ["console"], "propagate": False},
        # With DEBUG on, Django logs a failed request with its traceback; a
        # database error in it is reduced to its type and object names.
        "django": {
            "level": "INFO",
            "handlers": ["console"],
            "filters": ["redact_database_errors"],
            "propagate": False,
        },
        # Access logs are off. Their lines carry the full request target, query
        # string included (tokens, invitation and sign-in codes, search text);
        # plane.api.request logs each request without it. Naming the loggers
        # turns them off explicitly instead of through disable_existing_loggers,
        # which only reaches loggers created before Django configures logging.
        # The API entrypoint passes no --access-logfile either, so with
        # --preload, where the worker sets the loggers up afterwards, gunicorn
        # has no access handler to give them.
        "uvicorn.access": {"handlers": [], "level": "CRITICAL", "propagate": False},
        "gunicorn.access": {"handlers": [], "level": "CRITICAL", "propagate": False},
    },
}
