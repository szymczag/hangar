# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Production settings"""

import os

from .common import *  # noqa

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = int(os.environ.get("DEBUG", 0)) == 1

# Fork (see FORK.md row 226): production never allows an origin by pattern,
# whatever DEBUG is; only named origins (common.py) are allowed cross-origin.
CORS_ALLOWED_ORIGIN_REGEXES = []

# Honor the 'X-Forwarded-Proto' header for request.is_secure()
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# TLS terminates at the trusted ingress or Gateway. Use the canonical external
# host and port supplied by that proxy when Django constructs absolute URLs.
USE_X_FORWARDED_HOST = True
USE_X_FORWARDED_PORT = True

# Fork (see FORK.md): `manage.py check --deploy` runs in CI against these
# settings. Two of its warnings are about work the edge does, not Django:
#
# - security.W008 (SECURE_SSL_REDIRECT): the HTTP-to-HTTPS redirect happens
#   before a request reaches the API. Compose: Caddy's automatic HTTPS
#   (apps/proxy/Caddyfile.ce) redirects whenever SITE_ADDRESS is a host name.
#   Helm: the Gateway (charts/hangar/templates/gateway.yaml) has only an HTTPS
#   listener, and the Ingress always declares TLS for the public host. Turning
#   the redirect on here would also break plain-http installs, which the cookie
#   settings in common.py still support, and in-cluster probes that speak http.
# - security.W004 (SECURE_HSTS_SECONDS): the API shares its host with the web
#   and admin front ends, whose nginx sends Strict-Transport-Security on every
#   response (packages/csp/bin/nginx-headers.mjs), as the space app does
#   (apps/space/app/entry.server.tsx). HSTS applies to the whole host, so /api
#   and /auth are covered by the policy the browser already holds. The
#   all-in-one image is the exception: its Caddy serves the front ends itself
#   and removes space's HSTS (apps/proxy/Caddyfile.aio.ce), so it sends none.
SILENCED_SYSTEM_CHECKS = ["security.W004", "security.W008"]

INSTALLED_APPS += ("scout_apm.django",)  # noqa


# Scout Settings
SCOUT_MONITOR = os.environ.get("SCOUT_MONITOR", False)
SCOUT_KEY = os.environ.get("SCOUT_KEY", "")
SCOUT_NAME = "Hangar"

LOG_DIR = os.path.join(BASE_DIR, "logs")  # noqa

os.makedirs(LOG_DIR, exist_ok=True)

# Logging configuration
LOGGING = {
    "version": 1,
    "disable_existing_loggers": True,
    "formatters": {
        "verbose": {"format": "%(asctime)s [%(process)d] %(levelname)s %(name)s: %(message)s"},
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "fmt": "%(levelname)s %(asctime)s %(module)s %(name)s %(message)s",
        },
    },
    # Fork (see FORK.md): database errors are logged by type and object names;
    # their message and DETAIL quote row values (plane/utils/db_error_redaction.py).
    "filters": {
        # Task arguments and exception texts in Celery's own lines (plane/utils/logging.py).
        "redact_task_arguments": {"()": "plane.utils.logging.RedactTaskArgumentsFilter"},
        "redact_database_errors": {"()": "plane.utils.db_error_redaction.RedactDatabaseErrorFilter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "level": "INFO",
            "filters": ["redact_task_arguments", "redact_database_errors"],
        },
        "file": {
            "class": "plane.utils.logging.SizedTimedRotatingFileHandler",
            "filename": (
                os.path.join(BASE_DIR, "logs", "plane-debug.log")  # noqa
                if DEBUG
                else os.path.join(BASE_DIR, "logs", "plane-error.log")  # noqa
            ),
            "when": "s",
            "maxBytes": 1024 * 1024 * 1,
            "interval": 1,
            "backupCount": 5,
            "formatter": "json",
            "level": "DEBUG" if DEBUG else "ERROR",
            "filters": ["redact_task_arguments", "redact_database_errors"],
        },
    },
    # Fork (see FORK.md): every logger not named below (a module's
    # getLogger(__name__), a library) reaches the filtered console handler
    # instead of Python's unfiltered last-resort handler. The named loggers
    # do not propagate, so nothing is written twice.
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "plane.api.request": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.api": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.worker": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.exception": {
            "level": "DEBUG" if DEBUG else "ERROR",
            "handlers": ["console", "file"],
            "propagate": False,
        },
        "plane.external": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.authentication": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        "plane.migrations": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        # Content-Security-Policy violation reports (plane/web/views.py). Without
        # an entry here they reached only Python's last-resort handler, which
        # prints the message and drops every field of the report.
        "plane.security": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        # gunicorn's own messages: a worker started, killed or timed out. With
        # --preload the application loads in gunicorn's main process, where
        # disable_existing_loggers would otherwise silence them.
        "gunicorn.error": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
        # Celery's own messages: a task that failed or ran out of time, a lost
        # worker process or broker connection, a message no worker can run, the
        # reason why a worker stops. Naming "celery" keeps the loggers below it on,
        # which disable_existing_loggers would otherwise silence. They write through
        # the root logger. INFO also keeps out the pool's DEBUG lines, which
        # contain task arguments.
        "celery": {"level": "INFO"},
        # Without a "succeeded" line for every task and "Sending due task" for every
        # scheduled one.
        "celery.app.trace": {"level": "WARNING"},
        "celery.beat": {"level": "WARNING"},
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

# Fork (see FORK.md): say at startup when the per-address sign-in limit can be
# sidestepped. The check sits beside the NUM_PROXIES validation in common.py.
warn_if_num_proxies_unset()  # noqa: F405
