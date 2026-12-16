# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A webhook task that fails on a database error logs no row values.

The deactivation email and the delivery task both catch every exception and
log it. A NOT NULL violation's DETAIL quotes the rejected users row, password
hash included; neither task's log lines carry it. The handlers here have no
redaction filter, so the call sites themselves are checked.
"""

import io
import logging
import uuid
from unittest.mock import patch

import pytest
from django.db import transaction

from plane.bgtasks.webhook_task import send_webhook_deactivation_email, webhook_send_task
from plane.db.models import User

EMAIL = "webhook-row@example.com"


@pytest.fixture
def user(db):
    user = User.objects.create(email=EMAIL, username=uuid.uuid4().hex)
    user.set_password("a-password-that-is-hashed")
    user.save()
    return user


@pytest.fixture
def violate(user):
    """Raise a real NOT NULL violation whose DETAIL quotes the user row."""

    def raise_violation(*args, **kwargs):
        with transaction.atomic():
            User.objects.filter(pk=user.pk).update(last_login_uagent=None)

    return raise_violation


@pytest.fixture
def captured():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    loggers = [logging.getLogger(name) for name in ("plane.worker", "plane.exception")]
    saved = [(logger.handlers[:], logger.propagate, logger.level, logger.disabled) for logger in loggers]
    for logger in loggers:
        logger.handlers = [handler]
        logger.propagate = False
        logger.disabled = False
        logger.setLevel(logging.DEBUG)
    yield stream
    for logger, (handlers, propagate, level, disabled) in zip(loggers, saved):
        logger.handlers, logger.propagate, logger.disabled = handlers, propagate, disabled
        logger.setLevel(level)


def _assert_no_row(output, user):
    assert "IntegrityError" in output
    assert user.password[:40] not in output
    assert EMAIL not in output
    assert "DETAIL" not in output
    assert "Failing row" not in output


@pytest.mark.unit
def test_deactivation_email_failure_logs_no_row(user, violate, captured):
    with patch("plane.bgtasks.webhook_task.Webhook.objects.get", side_effect=violate):
        send_webhook_deactivation_email(
            webhook_id=str(uuid.uuid4()), receiver_id=str(user.id), current_site="https://hangar.test", reason="r"
        )

    output = captured.getvalue()
    assert "Failed to send email: IntegrityError" in output
    _assert_no_row(output, user)


@pytest.mark.unit
def test_delivery_failure_logs_no_row(user, violate, captured):
    with patch("plane.bgtasks.webhook_task.Webhook.objects.get", side_effect=violate):
        webhook_send_task(
            webhook_id=str(uuid.uuid4()),
            slug="workspace",
            event="issue",
            event_data={},
            action="POST",
            current_site="https://hangar.test",
            activity=None,
        )

    output = captured.getvalue()
    assert "Failed to send webhook: IntegrityError" in output
    _assert_no_row(output, user)
