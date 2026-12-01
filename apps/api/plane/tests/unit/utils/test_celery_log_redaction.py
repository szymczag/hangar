# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The worker's JSON log must not carry task arguments.

Celery logs "Task <name>[<id>] received" with the task's argsrepr and
kwargsrepr in ``extra={"data": ...}``; the JSON formatter printed them, so a
password-reset token or a sign-in code was in the worker's INFO log.
"""

import io
import json
import logging

from unittest.mock import MagicMock

import pytest
from celery.app import trace as celery_trace
from celery.worker.consumer import consumer as consumer_module
from celery.worker.consumer.consumer import Consumer

from plane import celery as plane_celery
from plane.utils.logging import RedactTaskArgumentsFilter, install_consumer_redaction

MARKER = "argument-marker-6f1c2b"


def _emit_received_line(handler):
    """Log the received line exactly as celery.worker.strategy does."""
    logger = logging.getLogger("celery.worker.strategy.test")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    context = {
        "id": "8a1d",
        "name": "plane.bgtasks.forgot_password_task.forgot_password",
        "args": f"('Ada', 'ada@example.com', 'MQ', '{MARKER}', 'https://hangar.test')",
        "kwargs": f"{{'value': '{MARKER}'}}",
        "eta": None,
    }
    logger.info(celery_trace.LOG_RECEIVED, context, extra={"data": context})


@pytest.mark.unit
@pytest.mark.parametrize("signal_handler", [plane_celery.setup_loggers, plane_celery.setup_task_loggers])
def test_the_worker_json_handlers_drop_task_arguments(signal_handler):
    target = logging.getLogger(f"hangar.test.{signal_handler.__name__}")
    target.handlers = []
    signal_handler(target)
    (handler,) = target.handlers
    stream = io.StringIO()
    handler.setStream(stream)

    _emit_received_line(handler)

    line = stream.getvalue()
    assert MARKER not in line
    record = json.loads(line.split("\n")[0])
    assert record["data"]["args"] == RedactTaskArgumentsFilter.REDACTED
    assert record["data"]["kwargs"] == RedactTaskArgumentsFilter.REDACTED
    # The line stays traceable.
    assert record["data"]["name"].endswith("forgot_password")
    assert record["data"]["id"] == "8a1d"
    assert "received" in record["message"]


@pytest.mark.unit
def test_records_without_task_context_pass_unchanged():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "plain %s", ("message",), None)
    record.data = {"other": "value"}
    assert RedactTaskArgumentsFilter().filter(record) is True
    assert record.getMessage() == "plain message"
    assert record.data == {"other": "value"}


# -- Lines the worker's consumer writes for a message it cannot run ------------

EMAIL = "consumer-marker@plane.so"
UNKNOWN_TASK = "plane.bgtasks.forgot_password_task.send_password_reset_email"


def _message():
    body = json.dumps([[EMAIL, "app"], {}, {"callbacks": None}]).encode()
    message = MagicMock()
    message.body = body
    message.headers = {
        "id": "4b2c",
        "task": UNKNOWN_TASK,
        "argsrepr": f"('{EMAIL}', 'app')",
        "kwargsrepr": "{}",
        "root_id": None,
    }
    message.delivery_info = {"routing_key": "celery", "exchange": "", "note": EMAIL}
    message.properties = {"correlation_id": "4b2c", "reply_to": None}
    message.content_type = "application/json"
    message.content_encoding = "utf-8"
    message.payload = None
    return message


def _consumer():
    consumer = Consumer.__new__(Consumer)
    consumer.app = MagicMock()
    consumer.event_dispatcher = None
    consumer.connection_errors = ()
    return consumer


@pytest.fixture
def consumer_log():
    """The consumer's logger, with the filter as the worker installs it, written as text and as JSON."""
    logger = install_consumer_redaction()
    stream = io.StringIO()
    text = logging.StreamHandler(stream)
    text.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    json_target = logging.getLogger("hangar.test.consumer_json")
    json_target.handlers = []
    plane_celery.setup_loggers(json_target)
    (json_handler,) = json_target.handlers
    json_stream = io.StringIO()
    json_handler.setStream(json_stream)
    saved = (logger.disabled, logger.propagate, logger.level)
    logger.disabled, logger.propagate = False, False
    logger.setLevel(logging.DEBUG)
    logger.addHandler(text)
    logger.addHandler(json_handler)
    try:
        yield lambda: stream.getvalue() + json_stream.getvalue()
    finally:
        logger.removeHandler(text)
        logger.removeHandler(json_handler)
        logger.disabled, logger.propagate, _ = saved
        logger.setLevel(saved[2])


@pytest.mark.unit
def test_an_unregistered_task_line_names_the_task_and_nothing_else(consumer_log):
    message = _message()

    _consumer().on_unknown_task(None, message, KeyError(UNKNOWN_TASK))

    written = consumer_log()
    assert "Received unregistered task of type" in written
    assert UNKNOWN_TASK in written
    assert "redacted" in written
    for secret in (EMAIL, "consumer-marker", "argsrepr", "routing_key"):
        assert secret not in written


@pytest.mark.unit
@pytest.mark.parametrize(
    "emit",
    [
        lambda consumer, message: consumer.on_invalid_task(None, message, ValueError(f"bad body {EMAIL}")),
        lambda consumer, message: consumer.on_unknown_message(None, message),
        lambda consumer, message: consumer.on_decode_error(message, ValueError(f"cannot decode {EMAIL}")),
    ],
    ids=["invalid-task", "unknown-message", "decode-error"],
)
def test_other_unusable_message_lines_carry_no_body(consumer_log, emit):
    emit(_consumer(), _message())

    written = consumer_log()
    assert "redacted" in written
    assert EMAIL not in written
    assert "consumer-marker" not in written


@pytest.mark.unit
def test_the_consumer_filter_is_installed_once():
    logger = install_consumer_redaction()
    install_consumer_redaction()
    assert sum(isinstance(f, RedactTaskArgumentsFilter) for f in logger.filters) == 1
    assert logger.name == consumer_module.logger.name
