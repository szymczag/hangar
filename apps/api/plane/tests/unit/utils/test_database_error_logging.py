# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Database errors reach the API and worker logs without their row values.

A NOT NULL violation on the users table carries the whole rejected row in its
DETAIL ("Failing row contains ..."), password hash included. ``log_exception``
and every configured log handler write only the error type, the constraint,
table and column names and the stack frames.
"""

import io
import logging
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from django.db import IntegrityError, transaction
from pythonjsonlogger.json import JsonFormatter

from plane import celery as plane_celery
from plane.db.models import User
from plane.utils.db_error_redaction import TRACE_LOGGER, RedactDatabaseErrorFilter, loggable_error
from plane.utils.exception_logger import log_exception

EMAIL = "row-values@example.com"
SETTINGS_DIR = Path(__file__).resolve().parents[3] / "settings"


@pytest.fixture
def violation(db):
    """A real NOT NULL violation whose DETAIL quotes the user row."""
    user = User.objects.create(email=EMAIL, username=uuid.uuid4().hex)
    user.set_password("a-password-that-is-hashed")
    user.save()
    try:
        with transaction.atomic():
            User.objects.filter(pk=user.pk).update(last_login_uagent=None)
    except IntegrityError as exc:
        detail = exc.__cause__.diag.message_detail
        # Postgres shortens long values in DETAIL, so the hash appears as a
        # prefix. The test is only meaningful while DETAIL really carries it.
        hash_prefix = user.password[:40]
        assert hash_prefix in detail and EMAIL in detail
        return exc, hash_prefix
    pytest.fail("the update did not violate NOT NULL")


@pytest.fixture(autouse=True)
def restore_loggers():
    names = ("plane.exception", "hangar.test.unfiltered", "hangar.test.filtered")
    saved = {
        name: (logging.getLogger(name).handlers[:], logging.getLogger(name).propagate, logging.getLogger(name).level)
        for name in names
    }
    yield
    for name, (handlers, propagate, level) in saved.items():
        logger = logging.getLogger(name)
        logger.handlers, logger.propagate = handlers, propagate
        logger.setLevel(level)


def _capture(logger_name, *filters):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("%(levelname)s %(name)s %(message)s"))
    for log_filter in filters:
        handler.addFilter(log_filter)
    logger = logging.getLogger(logger_name)
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    return logger, stream


def _assert_no_row_values(text, password_hash):
    assert password_hash not in text
    assert EMAIL not in text
    assert "Failing row" not in text
    assert "null value in column" not in text


@pytest.mark.unit
class TestLogException:
    @pytest.mark.parametrize("warning", [False, True])
    def test_names_the_error_without_row_values(self, violation, warning):
        exc, password_hash = violation
        _, stream = _capture("plane.exception")

        log_exception(exc, warning=warning)

        text = stream.getvalue()
        _assert_no_row_values(text, password_hash)
        assert "IntegrityError (table users, column last_login_uagent)" in text

    def test_keeps_the_stack_frames(self, violation):
        exc, _ = violation
        _, stream = _capture("plane.exception")

        log_exception(exc)

        assert "Traceback (most recent call last)" in stream.getvalue()
        assert "test_database_error_logging.py" in stream.getvalue()

    def test_an_error_raised_from_a_database_error_is_named_by_both(self, violation):
        exc, password_hash = violation
        try:
            raise RuntimeError(str(exc)) from exc
        except RuntimeError as wrapped:
            assert loggable_error(wrapped) == "RuntimeError from IntegrityError (table users, column last_login_uagent)"
            _, stream = _capture("plane.exception")
            log_exception(wrapped)
        _assert_no_row_values(stream.getvalue(), password_hash)

    def test_other_errors_are_logged_as_before(self):
        _, stream = _capture("plane.exception")

        log_exception(ValueError("an ordinary message"))

        assert "an ordinary message" in stream.getvalue()


@pytest.mark.unit
class TestHandlerFilter:
    def test_without_the_filter_the_row_reaches_the_log(self, violation):
        exc, password_hash = violation
        logger, stream = _capture("hangar.test.unfiltered")
        try:
            raise exc
        except IntegrityError:
            logger.exception("Unexpected failure")
        assert password_hash in stream.getvalue()

    def test_exc_info_message_and_arguments_are_redacted(self, violation):
        exc, password_hash = violation
        logger, stream = _capture("hangar.test.filtered", RedactDatabaseErrorFilter())
        try:
            raise exc
        except IntegrityError as caught:
            logger.exception("Unexpected failure")
            logger.exception(caught)
            logger.error("Failed with %s", caught)
            logger.warning("Failed", exc_info=True)

        text = stream.getvalue()
        _assert_no_row_values(text, password_hash)
        assert text.count("IntegrityError (table users, column last_login_uagent)") >= 4
        assert "Unexpected failure" in text

    def test_configured_handlers_carry_the_filter(self):
        # production.py: the console and file handlers; local.py: the console
        # handler and the django logger.
        for name, uses in (("production.py", 2), ("local.py", 2)):
            text = (SETTINGS_DIR / name).read_text()
            assert '"()": "plane.utils.db_error_redaction.RedactDatabaseErrorFilter"' in text, name
            assert len(re.findall(r'"filters": \["redact_database_errors"\]', text)) == uses, name

    def test_worker_json_handler_carries_the_filter(self):
        handler = plane_celery._json_handler()
        assert any(isinstance(item, RedactDatabaseErrorFilter) for item in handler.filters)


@plane_celery.app.task(name="hangar.tests.violate_not_null")
def violate_not_null(user_id):
    with transaction.atomic():
        User.objects.filter(pk=user_id).update(last_login_uagent=None)


@pytest.fixture
def worker_logging(db):
    """Root and trace loggers set up as a worker has them, restored afterwards.

    Celery puts its own plain (colour) handler on the root logger first; the
    after_setup_logger signal then adds the JSON handler and the filters.
    """
    root = logging.getLogger()
    trace = logging.getLogger(TRACE_LOGGER)
    saved = (root.handlers[:], root.level, trace.filters[:], trace.disabled, trace.level)
    plain_stream, json_stream = io.StringIO(), io.StringIO()
    plain = logging.StreamHandler(plain_stream)
    plain.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    root.handlers = [plain]
    root.setLevel(logging.INFO)
    trace.disabled = False
    trace.setLevel(logging.NOTSET)
    yield root, trace, plain_stream, json_stream
    root.handlers, level, trace.filters, trace.disabled, trace_level = saved
    root.setLevel(level)
    trace.setLevel(trace_level)


def _run_failing_task(violation_user_id):
    result = violate_not_null.apply(args=(str(violation_user_id),), throw=False)
    assert result.failed()


@pytest.mark.unit
class TestCeleryTaskFailure:
    def _user(self):
        user = User.objects.create(email=EMAIL, username=uuid.uuid4().hex)
        user.set_password("a-password-that-is-hashed")
        user.save()
        return user, user.password[:40]

    def test_without_the_filters_the_failure_line_carries_the_row(self, worker_logging):
        _, trace, plain_stream, _ = worker_logging
        trace.filters = [f for f in trace.filters if not isinstance(f, RedactDatabaseErrorFilter)]
        user, hash_prefix = self._user()

        _run_failing_task(user.id)

        assert hash_prefix in plain_stream.getvalue()

    def test_no_handler_prints_the_row(self, worker_logging):
        root, _, plain_stream, json_stream = worker_logging
        plane_celery.setup_loggers(root)
        # Point the JSON handler the signal added at a buffer.
        json_handler = root.handlers[-1]
        json_handler.setStream(json_stream)
        user, hash_prefix = self._user()

        _run_failing_task(user.id)

        for output in (plain_stream.getvalue(), json_stream.getvalue()):
            assert "IntegrityError (table users, column last_login_uagent)" in output
            _assert_no_row_values(output, hash_prefix)
            assert "DETAIL" not in output

    def test_a_context_with_detail_and_no_exception_is_replaced(self):
        record = logging.LogRecord(
            "celery.app.trace", logging.ERROR, __file__, 1, "Task %(name)s raised: %(exc)s", None, None
        )
        context = {
            "name": "t",
            "exc": "IntegrityError('x\\nDETAIL:  Failing row contains (secret)')",
            "traceback": "...",
        }
        record.args, record.data = context, context

        RedactDatabaseErrorFilter().filter(record)

        assert "secret" not in record.getMessage()
        assert "secret" not in str(record.data)

    def test_arguments_that_cannot_be_rendered_do_not_raise(self, violation):
        exc, _ = violation

        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")

        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "%s %s", (exc, Unprintable()), None)

        assert RedactDatabaseErrorFilter().filter(record) is True
        assert "IntegrityError" in record.getMessage()


# A database error whose text quotes a row, logged after the settings module's
# LOGGING is applied. Run in a subprocess: importing a settings module here
# would extend the shared INSTALLED_APPS and MIDDLEWARE of the test settings.
# The error text arrives in argv, so no source line of the probe holds it: a
# traceback of `python -c` code prints its source lines (Python 3.13+).
ROOT_PROBE = """
import importlib, logging, logging.config, sys
from django.db import IntegrityError

settings = importlib.import_module(sys.argv[1])
logging.config.dictConfig(settings.LOGGING)
try:
    raise IntegrityError(sys.argv[2])
except IntegrityError as exc:
    logging.getLogger("thirdparty.x").warning("third-party failure", exc_info=True)
    logging.getLogger("plane.ext.views.project_copy").warning("module failure", exc_info=True)
    logging.getLogger("plane.exception").error("configured failure", exc_info=True)
"""


@pytest.mark.unit
@pytest.mark.parametrize("module", ["plane.settings.production", "plane.settings.local"])
def test_unconfigured_loggers_reach_the_filtered_handler(module):
    marker = "probe-row-marker"
    error_text = f'null value in column "x"\nDETAIL:  Failing row contains ({marker})'
    api_root = Path(__file__).resolve().parents[4]
    env = {**os.environ, "DEBUG": "0", "DJANGO_SETTINGS_MODULE": module}
    result = subprocess.run(
        [sys.executable, "-c", ROOT_PROBE, module, error_text],
        cwd=api_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    output = result.stdout + result.stderr

    assert marker not in output
    assert "DETAIL" not in output
    # Each line was written, by the filtered handler, exactly once.
    for message in ("third-party failure", "module failure", "configured failure"):
        assert output.count(message) == 1, (message, output)
    assert output.count("IntegrityError") >= 3
