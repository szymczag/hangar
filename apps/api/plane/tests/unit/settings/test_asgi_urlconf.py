# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Importing the ASGI application loads the URL configuration.

Django loads it on the first request otherwise, and with it every view, so the
first requests of each new worker waited more than a second. The import must not
open a database connection: with `--preload` the workers would share it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[4]

PROBE = """
import json
import plane.asgi
from django.db import connections
from django.urls import get_resolver

print(json.dumps({
    "urls_loaded": "url_patterns" in vars(get_resolver()),
    "database_opened": any(c.connection is not None for c in connections.all(initialized_only=True)),
}))
"""


@pytest.mark.unit
def test_importing_the_application_loads_the_urls_and_opens_no_connection():
    result = subprocess.run(
        [sys.executable, "-c", PROBE], cwd=API_ROOT, env=os.environ, capture_output=True, text=True, timeout=120
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"urls_loaded": True, "database_opened": False}
