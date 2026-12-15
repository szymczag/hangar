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
import re
import uuid
from pathlib import Path

import pytest
from django.db import IntegrityError, transaction
from pythonjsonlogger.json import JsonFormatter

from plane import celery as plane_celery
from plane.db.models import User
from plane.utils.db_error_redaction import RedactDatabaseErrorFilter, loggable_error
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
        for name, handlers in (("production.py", 2), ("local.py", 1)):
            text = (SETTINGS_DIR / name).read_text()
            assert '"()": "plane.utils.db_error_redaction.RedactDatabaseErrorFilter"' in text, name
            assert len(re.findall(r'"filters": \["redact_database_errors"\]', text)) == handlers, name

    def test_worker_json_handler_carries_the_filter(self):
        handler = plane_celery._json_handler()
        assert any(isinstance(item, RedactDatabaseErrorFilter) for item in handler.filters)
