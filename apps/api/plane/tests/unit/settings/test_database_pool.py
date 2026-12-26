# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The API's database connection pool (FORK.md row 307)."""

import ast
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import connection

from plane.settings import common

API_ROOT = Path(__file__).resolve().parents[4]
MIDDLEWARE = "plane.middleware.release_connection.ReleaseDatabaseConnectionMiddleware"
POOL = {"min_size": 1, "max_size": 7, "timeout": 10, "max_idle": 60, "reconnect_timeout": 5}
TIMEOUTS = {"connect_timeout": 5, "tcp_user_timeout": 5000, "keepalives_idle": 10, "keepalives_interval": 5}


@pytest.fixture
def load_settings(monkeypatch):
    """Re-execute settings/common.py with these environment variables."""
    for name in ("DATABASE_POOL_SIZE", "ENABLE_READ_REPLICA", "DATABASE_READ_REPLICA_URL"):
        monkeypatch.delenv(name, raising=False)

    def _load(**environment):
        for name, value in environment.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(common)

    yield _load
    monkeypatch.undo()
    importlib.reload(common)


@pytest.mark.unit
@pytest.mark.parametrize("environment", [{}, {"DATABASE_POOL_SIZE": "0"}])
def test_there_is_no_pool_unless_a_size_is_set(load_settings, environment):
    settings = load_settings(**environment)

    assert "pool" not in settings.DATABASES["default"].get("OPTIONS", {})
    assert MIDDLEWARE not in settings.MIDDLEWARE


@pytest.mark.unit
def test_the_pool_keeps_the_options_of_the_database_url(load_settings):
    settings = load_settings(
        DATABASE_POOL_SIZE="7",
        DATABASE_URL="postgresql://u:p@db/x?sslmode=require&options=-c%20jit%3Doff&conn_max_age=60"
        "&tcp_user_timeout=60000",
    )

    database = settings.DATABASES["default"]
    assert database["OPTIONS"]["sslmode"] == "require"
    assert database["OPTIONS"]["options"] == "-c jit=off"
    assert int(database["OPTIONS"]["tcp_user_timeout"]) == 60000
    assert database["OPTIONS"]["keepalives_idle"] == 10
    assert database["OPTIONS"]["pool"] == POOL
    assert database["CONN_MAX_AGE"] == 0
    assert database["ENGINE"] == "plane.utils.pooled_postgresql"
    assert settings.MIDDLEWARE[0] == MIDDLEWARE


@pytest.mark.unit
def test_the_pool_works_without_a_database_url(load_settings):
    settings = load_settings(DATABASE_POOL_SIZE="7", DATABASE_URL="", POSTGRES_HOST="db")

    assert settings.DATABASES["default"]["HOST"] == "db"
    assert settings.DATABASES["default"]["OPTIONS"] == {**TIMEOUTS, "pool": POOL}


@pytest.mark.unit
def test_the_read_replica_has_a_pool_of_its_own(load_settings):
    settings = load_settings(
        DATABASE_POOL_SIZE="7",
        ENABLE_READ_REPLICA="1",
        DATABASE_READ_REPLICA_URL="postgresql://u:p@replica/x?sslmode=require",
    )

    assert settings.DATABASES["replica"]["OPTIONS"] == {**TIMEOUTS, "sslmode": "require", "pool": POOL}
    assert settings.DATABASES["default"]["OPTIONS"]["pool"] == POOL


@pytest.mark.unit
@pytest.mark.parametrize("value", ["-1", "501", "", "many"])
def test_a_size_that_cannot_work_stops_startup(load_settings, value):
    with pytest.raises(ImproperlyConfigured, match="^API_DATABASE_POOL_SIZE must be"):
        load_settings(DATABASE_POOL_SIZE=value)


@pytest.mark.unit
def test_only_the_api_server_gets_the_pool():
    entrypoint = (API_ROOT / "bin" / "docker-entrypoint-api.sh").read_text()
    commands = [line for line in entrypoint.splitlines() if line and not line.startswith("#")]

    assert commands[-2] == 'export DATABASE_POOL_SIZE="${API_DATABASE_POOL_SIZE:-20}"'
    assert commands[-1].startswith("exec gunicorn ")
    for script in (API_ROOT / "bin").iterdir():
        if script.name != "docker-entrypoint-api.sh":
            assert "DATABASE_POOL_SIZE" not in script.read_text(), script.name


@pytest.mark.unit
def test_workers_are_forked_from_a_loaded_application_and_replaced_rarely():
    command = (API_ROOT / "bin" / "docker-entrypoint-api.sh").read_text().splitlines()[-1]

    assert " --preload " in command
    assert " --max-requests 10000 --max-requests-jitter 2000" in command
    assert " -k plane.gunicorn_worker.DrainingUvicornWorker " in command


PLANNER = """
import json, sys, threading, time
import django
django.setup()
from datetime import datetime, timezone
from django.db import connection
from plane.authentication.utils.outbound import OutboundResponse
from plane.db.models import User, Workspace
from plane.ext.capacity import calculation, google

def fetch(*args, **kwargs):
    time.sleep(0.1)
    return OutboundResponse(200, b"{}")

def google_busy(trainer, start, end):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    google._request("GET", "https://www.googleapis.com/x", origin=google.GOOGLE_API_ORIGIN)
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return [], "connected", "fresh"

google.fetch_validated = fetch
calculation._google_busy = google_busy
workspace, viewer = Workspace.objects.get(slug=sys.argv[1]), User.objects.get(pk=sys.argv[2])
window = {"start": datetime(2026, 9, 14, tzinfo=timezone.utc), "end": datetime(2026, 9, 21, tzinfo=timezone.utc)}
connection.close()
results = []

def request():
    try:
        rows = calculation.calculate_workspace_capacity(workspace=workspace, viewer=viewer, **window)
        results.append(sorted({row["availability_status"] for row in rows}))
    except Exception as error:
        results.append(type(error).__name__)
    finally:
        connection.close()

threads = [threading.Thread(target=request) for _ in range(6)]
[thread.start() for thread in threads]
[thread.join() for thread in threads]
connection.close_pool()
print(json.dumps(results))
"""


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_planner_requests_finish_with_a_pool_of_two(workspace, create_user):
    """Six requests of eight threads each. When a request or a waiting thread
    keeps its connection, they wait for each other until the pool gives up."""
    from plane.db.models import WorkspaceMember
    from plane.ext.models import TrainerProfile
    from plane.tests.factories import UserFactory

    for _ in range(8):
        user = UserFactory()
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
        TrainerProfile.objects.create(workspace=workspace, user=user)

    database = connection.settings_dict
    url = f"postgresql://{database['USER']}:{database['PASSWORD']}@{database['HOST']}:{database['PORT'] or 5432}"
    result = subprocess.run(
        [sys.executable, "-c", PLANNER, workspace.slug, str(create_user.pk)],
        cwd=API_ROOT,
        env={**os.environ, "DATABASE_POOL_SIZE": "2", "DATABASE_URL": f"{url}/{database['NAME']}"},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [["fresh"]] * 6


# What a statement leaves behind on its connection reaches the next request.
SESSION_STATE = re.compile(
    r"(?:^|;)\s*(?-i:SET|set)\s+(?!LOCAL\b)(?:SESSION\s+)?"
    r"(?:[a-z_.]+\s*(?:=|\bTO\b)|TIME\s+ZONE\b|ROLE\b|AUTHORIZATION\b|CHARACTERISTICS\b)"
    r"|\bset_config\s*\([^()]*,\s*(?:false|'f(?:alse)?')\s*\)"
    r"|\bpg_(?:try_)?advisory_lock(?:_shared)?\s*\("
    r"|(?:^|;)\s*LISTEN\s"
    r"|\bCREATE\s+TEMP(?:ORARY)?\s",
    re.MULTILINE | re.IGNORECASE,
)


def _strings(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.JoinedStr):
            yield "".join(part.value if isinstance(part, ast.Constant) else "x" for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


@pytest.mark.unit
@pytest.mark.parametrize(
    "statement, found",
    [
        ("SET statement_timeout = '5s'", True),
        ("SET SESSION lock_timeout TO 5", True),
        ("set statement_timeout to 5", True),
        ("SET TIME ZONE 'UTC'", True),
        ("SET ROLE reader", True),
        ("SET SESSION AUTHORIZATION reader", True),
        ("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY", True),
        ("SELECT set_config('jit', 'off', false)", True),
        ("SELECT pg_advisory_lock(1)", True),
        ("SET LOCAL statement_timeout = '5s'", False),
        ("SET LOCAL ROLE reader", False),
        ("SELECT set_config('jit', 'off', true)", False),
        ("SELECT pg_advisory_xact_lock(%s)", False),
        ("UPDATE users SET name = 'x'", False),
    ],
)
def test_the_session_state_pattern(statement, found):
    assert bool(SESSION_STATE.search(statement)) is found


@pytest.mark.unit
def test_no_sql_leaves_state_on_a_shared_connection():
    root = API_ROOT / "plane"
    offenders = [
        f"{path.relative_to(root)}: {text.strip()[:80]}"
        for path in root.rglob("*.py")
        if not {"tests", "migrations"} & set(path.relative_to(root).parts)
        for text in _strings(path)
        if SESSION_STATE.search(text)
    ]

    assert offenders == [], "use SET LOCAL or pg_advisory_xact_lock inside a transaction"
