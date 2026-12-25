# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The server access logs stay off in the deployed and local settings.

uvicorn's and gunicorn's access lines carry the full request target, query
string included. Both settings modules name the two loggers with no handlers,
so they are off whether or not they existed when Django configured logging.
Each module is imported in a subprocess: importing it here would extend the
shared INSTALLED_APPS and MIDDLEWARE of the test settings.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[4]

ACCESS_LOGGERS = ("uvicorn.access", "gunicorn.access")

PROBE = """
import importlib, io, json, logging, logging.config, sys

# The loggers exist, with a handler, before Django's configuration runs:
# the order of a worker that sets up its loggers before loading the app.
stream = io.StringIO()
for name in ("uvicorn.access", "gunicorn.access"):
    logging.getLogger(name).addHandler(logging.StreamHandler(stream))

settings = importlib.import_module(sys.argv[1])
logging.config.dictConfig(settings.LOGGING)
for name in ("uvicorn.access", "gunicorn.access"):
    logging.getLogger(name).info('127.0.0.1 - "GET /auth/magic?token=probe-secret HTTP/1.1" 200')

print(json.dumps({"loggers": settings.LOGGING["loggers"], "emitted": stream.getvalue()}))
"""


def _probe(module):
    env = {**os.environ, "DEBUG": "0", "DJANGO_SETTINGS_MODULE": module}
    result = subprocess.run(
        [sys.executable, "-c", PROBE, module],
        cwd=API_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.unit
@pytest.mark.parametrize("module", ["plane.settings.production", "plane.settings.local"])
def test_access_loggers_are_off(module):
    probe = _probe(module)

    for name in ACCESS_LOGGERS:
        assert probe["loggers"][name] == {"handlers": [], "level": "CRITICAL", "propagate": False}
    assert probe["emitted"] == ""


@pytest.mark.unit
def test_gunicorn_can_still_report_its_workers():
    """With --preload Django configures logging in gunicorn's main process."""
    assert _probe("plane.settings.production")["loggers"]["gunicorn.error"] == {
        "level": "INFO",
        "handlers": ["console"],
        "propagate": False,
    }


@pytest.mark.unit
def test_api_entrypoint_writes_no_access_log():
    entrypoint = (API_ROOT / "bin" / "docker-entrypoint-api.sh").read_text()
    assert "exec gunicorn" in entrypoint
    assert "--access-logfile" not in entrypoint
    assert "--access-logformat" not in entrypoint
