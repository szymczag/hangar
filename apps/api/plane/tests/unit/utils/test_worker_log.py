# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a worker and the scheduler write with the production settings.

``disable_existing_loggers`` used to silence Celery's own loggers, so a task that
failed, ran out of time or was unknown left no line. The probes run in
subprocesses: importing the production settings here would change the shared test
settings. The first one is a real worker with a process pool on Celery's
in-memory broker. The secret markers reach the probes in the environment, so no
source line in a traceback holds them.
"""

import json
import logging
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from amqp.exceptions import AccessRefused, FrameSyntaxError, NotFound
from billiard.exceptions import WorkerLostError

from plane.utils.logging import RedactTaskArgumentsFilter, RepeatedLineFilter, describe_error

API_ROOT = Path(__file__).resolve().parents[4]
ARGUMENT = "argument-marker-51c0"
ERROR_TEXT = "error-text-marker-88d2"
PASSWORD = "broker-password-marker-07fe"
SECRETS = (ARGUMENT, ERROR_TEXT, PASSWORD)

WORKER_PROBE = """
import os, signal, sys, threading, time
from pathlib import Path

import celery.bin.celery  # the entry point of the "celery" command
from plane.celery import app
from celery.exceptions import Reject, WorkerLostError
from celery.signals import task_failure

argument, text, done = os.environ["ARGUMENT"], os.environ["ERROR_TEXT"], Path(os.environ["DONE"])
app.conf.broker_transport_options = {}  # the in-memory broker confirms nothing
app.conf.worker_lost_wait = 0.5

@app.task(name="probe.succeeds")
def succeeds(value):
    return value

@app.task(name="probe.fails")
def fails(value):
    try:
        {}[value]
    except KeyError as exc:
        raise ValueError(text) from exc

@app.task(name="probe.retries", bind=True, max_retries=1)
def retries(self, value):
    raise self.retry(exc=ValueError(text), countdown=0)

@app.task(name="probe.gives_up", bind=True, max_retries=0)
def gives_up(self, value):
    raise self.retry(exc=ValueError(text))

@app.task(name="probe.rejects")
def rejects(value):
    raise Reject(text)

@app.task(name="probe.soft", soft_time_limit=1)
def soft(value):
    time.sleep(20)

@app.task(name="probe.hard", time_limit=1)
def hard(value):
    time.sleep(20)

@app.task(name="probe.killed")
def killed(value):
    os.kill(os.getpid(), signal.SIGKILL)

@app.task(name="probe.last")
def last():
    done.touch()

def publish(body):
    with app.producer_pool.acquire() as producer:
        producer.publish(body, routing_key="celery", content_type="application/json", content_encoding="utf-8")

for task in (succeeds, fails, retries, gives_up, rejects, soft, hard, killed):
    task.apply_async((argument,), task_id="id-" + task.name)
app.send_task("probe.succeeds", (argument, argument), task_id="id-wrong-arguments")
app.send_task("probe.unknown", (argument,), task_id="id-unknown")
publish('{"note": "%s"}' % argument)
publish('{"task": "probe.succeeds", "args": [], "kwargs": "%s"}' % argument)
publish('{"broken": "%s' % argument)
last.apply_async()

lost = threading.Event()

@task_failure.connect(weak=False)
def note_lost_process(exception, **kwargs):
    if isinstance(exception, WorkerLostError):
        lost.set()

def stop_when_done():
    for _ in range(600):
        if done.exists() and lost.is_set():
            break
        time.sleep(0.1)
    time.sleep(0.5)
    os.kill(os.getpid(), signal.SIGTERM)

threading.Thread(target=stop_when_done, daemon=True).start()
sys.argv = ["celery"]
app.worker_main(["worker", "-l", "info", "-c", "1", "-Q", "celery", "--without-gossip",
                 "--without-mingle", "--without-heartbeat"])
"""

# The lines about the broker, from Celery's own code, with a broker URL that has a password.
BROKER_PROBE = """
import logging, os
from unittest.mock import MagicMock

import celery.bin.celery
from amqp.exceptions import AccessRefused, ConnectionForced, NotAllowed
from billiard.exceptions import RestartFreqExceeded
from plane.celery import app
from celery.beat import SchedulingError, Service
from celery.worker.consumer.consumer import Consumer, crit
from celery.worker.worker import WorkController

app.loader.import_default_modules()
app.log.setup("DEBUG", redirect_stdouts=False)
# What the pool logs for each task at DEBUG.
logging.getLogger("celery.pool").debug("TaskPool: Apply %s (args:%s kwargs:%s)", "task", os.environ["ARGUMENT"], {})

refused = AccessRefused("ACCESS_REFUSED - Login was refused using authentication mechanism PLAIN.", (0, 0),
                        reply_code=403)
worker = MagicMock()
worker.blueprint.start.side_effect = refused
WorkController.start(worker)

consumer = MagicMock(app=app, conninfo=app.connection_for_read(), prefetch_multiplier=1, max_prefetch_count=4)
Consumer.on_connection_error_before_connected(consumer, ConnectionRefusedError(111, os.environ["ERROR_TEXT"]))
try:
    raise ConnectionForced("CONNECTION_FORCED - broker forced connection closure with reason 'shutdown'", (0, 0),
                           reply_code=320)
except ConnectionForced as exc:
    Consumer.on_connection_error_after_connected(consumer, exc)

# Without the virtual host the consumer tries again without a pause.
not_allowed = NotAllowed("NOT_ALLOWED - vhost hangar not found", (10, 40), reply_code=530)
for _ in range(20):
    Consumer.on_connection_error_before_connected(consumer, not_allowed)
    crit("Frequent restarts detected: %r", RestartFreqExceeded("5 in 1s"))

# A stopped broker: Celery waits between the attempts, in the end always for as long.
connection = MagicMock(alt=None, as_uri=app.connection_for_read().as_uri)
connection.ensure_connection.side_effect = lambda on_error, *args, **kwargs: [
    on_error(ConnectionRefusedError(111, "refused"), 30) for _ in range(3)
]
Consumer.ensure_connected(consumer, connection)

scheduler = Service(app, scheduler_cls="celery.beat:Scheduler").get_scheduler(lazy=True)
entry = MagicMock(task="probe.scheduled")
entry.name = "probe-entry"
def fail(*args, **kwargs):
    try:
        raise refused
    except AccessRefused as exc:
        raise SchedulingError(os.environ["ERROR_TEXT"]) from exc
scheduler.apply_async = fail
scheduler.apply_entry(entry)
"""


def _run(probe, tmp_path, broker):
    env = {
        **os.environ,
        "DEBUG": "0",
        "DJANGO_SETTINGS_MODULE": "plane.settings.production",
        "AMQP_URL": broker,
        "ARGUMENT": ARGUMENT,
        "ERROR_TEXT": ERROR_TEXT,
        "DONE": str(tmp_path / "done"),
        "C_FORCE_ROOT": "1",
    }
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    return result.stdout + result.stderr


def _json_lines(output):
    """The JSON lines of Celery's loggers; every such line is also written as plain text."""
    lines = [json.loads(line[line.index("{") :]) for line in output.splitlines() if re.match(r'"?\{"levelname', line)]
    return [line for line in lines if line["name"].split(".")[0] in ("celery", "multiprocessing")]


def _named(output, *texts):
    return [line for line in _json_lines(output) if all(text in line["message"] for text in texts)]


@pytest.fixture(scope="module")
def worker_output(tmp_path_factory):
    return _run(WORKER_PROBE, tmp_path_factory.mktemp("worker"), "memory://")


@pytest.fixture(scope="module")
def broker_output(tmp_path_factory):
    return _run(BROKER_PROBE, tmp_path_factory.mktemp("broker"), f"amqp://hangar:{PASSWORD}@broker.invalid:5672/hangar")


@pytest.mark.unit
class TestWorker:
    @pytest.mark.parametrize(
        ("level", "message"),
        [
            ("ERROR", "Task probe.fails[id-probe.fails] raised unexpected: ValueError from KeyError"),
            ("ERROR", "Task probe.gives_up[id-probe.gives_up] raised unexpected: ValueError"),
            ("ERROR", "Task probe.succeeds[id-wrong-arguments] raised unexpected: TypeError"),
            ("WARNING", "Task probe.rejects[id-probe.rejects] Reject"),
            ("WARNING", "Soft time limit (1s) exceeded for probe.soft[id-probe.soft]"),
            ("ERROR", "Task probe.soft[id-probe.soft] raised unexpected: SoftTimeLimitExceeded"),
            ("ERROR", "Hard time limit (1s) exceeded for probe.hard[id-probe.hard]"),
            (
                "ERROR",
                "Task probe.killed[id-probe.killed] failed: "
                "WorkerLostError (Worker exited prematurely: signal 9 (SIGKILL)",
            ),
            ("ERROR", "Received unregistered task of type probe.unknown[id-unknown]."),
            ("WARNING", "Received and deleted unknown message;"),
            ("ERROR", "Received invalid task message (InvalidTaskError)."),
            ("CRITICAL", "Can't decode message body (DecodeError);"),
        ],
    )
    def test_each_failure_has_one_line(self, worker_output, level, message):
        lines = _named(worker_output, message)
        assert [line["levelname"] for line in lines] == [level], worker_output
        # The plain console format of the same line.
        plain = [line for line in worker_output.splitlines() if message in line and '{"levelname' not in line]
        assert len(plain) == 1

    def test_a_task_error_has_the_stack_frames_of_both_errors(self, worker_output):
        (line,) = _named(worker_output, "probe.fails", "raised unexpected")
        assert line["exc_info"].count("in fails") == 2
        assert line["exc_info"].endswith("ValueError")

    def test_no_line_holds_an_argument_or_an_exception_text(self, worker_output):
        assert "probe.last" in worker_output
        for secret in SECRETS:
            assert secret not in worker_output

    def test_a_successful_task_leaves_only_the_received_line(self, worker_output):
        assert len(_named(worker_output, "id-probe.succeeds")) == 1
        assert _named(worker_output, "Task probe.succeeds[id-probe.succeeds] received")

    def test_a_retry_leaves_only_received_lines(self, worker_output):
        assert not _named(worker_output, "probe.retries", "retry:")


@pytest.mark.unit
class TestBroker:
    @pytest.mark.parametrize(
        "message",
        [
            "Unrecoverable error: AccessRefused (ACCESS_REFUSED - Login was refused",
            "consumer: Cannot connect to amqp://hangar:**@broker.invalid:5672/hangar: "
            "ConnectionRefusedError (Connection refused).\nTrying to reconnect...",
            "consumer: Connection to broker lost.",
            "Message Error: SchedulingError from AccessRefused (ACCESS_REFUSED - Login was refused",
        ],
    )
    def test_the_reason_is_logged_once(self, broker_output, message):
        assert len(_named(broker_output, message)) == 1, broker_output

    def test_a_lost_connection_names_what_the_broker_said(self, broker_output):
        (line,) = _named(broker_output, "Connection to broker lost")
        assert "CONNECTION_FORCED - broker forced connection closure with reason 'shutdown'" in line["message"]
        assert "exc_info" not in line

    @pytest.mark.parametrize(
        "message", ["NotAllowed (NOT_ALLOWED - vhost hangar not found)", "Frequent restarts detected"]
    )
    def test_attempts_without_a_pause_are_logged_once_in_each_format(self, broker_output, message):
        assert len(_named(broker_output, message)) == 1
        plain = [line for line in broker_output.splitlines() if message in line and '{"levelname' not in line]
        assert len(plain) == 1

    def test_every_attempt_against_a_stopped_broker_is_logged(self, broker_output):
        assert len(_named(broker_output, "ConnectionRefusedError", "Trying again in 30.00 seconds")) == 3

    def test_the_scheduler_does_not_log_every_task_it_sends(self, broker_output):
        assert not _named(broker_output, "Sending due task")

    def test_no_line_holds_the_password_an_exception_text_or_an_argument(self, broker_output):
        for secret in SECRETS:
            assert secret not in broker_output


@pytest.mark.unit
class TestDescribeError:
    @pytest.mark.parametrize(
        ("error", "expected"),
        [
            (ValueError(ERROR_TEXT), "ValueError"),
            (OSError(2, ERROR_TEXT, ERROR_TEXT), "FileNotFoundError (No such file or directory)"),
            (OSError(ERROR_TEXT), "OSError"),
            (socket.gaierror(socket.EAI_NONAME, ERROR_TEXT), "gaierror (EAI_NONAME)"),
            (socket.gaierror(ERROR_TEXT), "gaierror"),
            (WorkerLostError(ERROR_TEXT), "WorkerLostError"),
            (WorkerLostError(f"Worker exited prematurely: {ERROR_TEXT} Job: 1."), "WorkerLostError"),
            (
                WorkerLostError("Worker exited prematurely: exitcode 1 Job: 12."),
                "WorkerLostError (Worker exited prematurely: exitcode 1 Job: 12.)",
            ),
            (
                WorkerLostError("Could not start worker processes"),
                "WorkerLostError (Could not start worker processes)",
            ),
            (NotFound("NOT_FOUND - no queue 'x'", (50, 10), reply_code=404), "NotFound (NOT_FOUND - no queue 'x')"),
            # Raised by the client, not sent by the broker.
            (AccessRefused(f"ACCESS_REFUSED - {ERROR_TEXT}"), "AccessRefused"),
            # A frame error can quote the frame.
            (FrameSyntaxError(f"FRAME_ERROR - {ERROR_TEXT}", (0, 0), reply_code=501), "FrameSyntaxError (FRAME_ERROR)"),
        ],
    )
    def test_only_a_known_reason_is_kept(self, error, expected):
        assert describe_error(error) == expected

    def test_errors_that_cannot_be_compared_are_told_apart(self):
        class Odd(Exception):
            def __eq__(self, other):
                raise RuntimeError(ERROR_TEXT)

        outer = Odd()
        outer.__cause__ = Odd()
        assert describe_error(outer) == "Odd from Odd"


@pytest.mark.unit
class TestRepeatedLines:
    RETRY = "consumer: Cannot connect to %s: %s.\n%s\n"

    def _written(self, line_filter, host, next_step="Trying to reconnect..."):
        record = logging.LogRecord("c", logging.ERROR, __file__, 1, self.RETRY, (host, "NotAllowed", next_step), None)
        return line_filter.filter(record)

    def test_a_repeated_line_returns_after_a_minute(self, monkeypatch):
        now = 1000.0
        monkeypatch.setattr("plane.utils.logging.time.monotonic", lambda: now)
        line_filter = RepeatedLineFilter()
        assert self._written(line_filter, "a")
        assert not self._written(line_filter, "a")
        assert self._written(line_filter, "b")
        now += 59
        assert not self._written(line_filter, "a")
        now += 1
        assert self._written(line_filter, "a")

    def test_it_remembers_a_limited_number_of_lines(self):
        line_filter = RepeatedLineFilter()
        for number in range(1000):
            assert self._written(line_filter, str(number))
        assert len(line_filter.written) <= RepeatedLineFilter.REMEMBERED


@pytest.mark.unit
class TestFilter:
    def _filtered(self, name, msg, args=None, exc_info=None, **extra):
        record = logging.LogRecord(name, logging.ERROR, __file__, 1, msg, args, exc_info)
        record.__dict__.update(extra)
        assert RedactTaskArgumentsFilter().filter(record)
        # Every handler has the filter; a second run changes nothing.
        once = (record.getMessage(), record.exc_text, getattr(record, "data", None))
        assert RedactTaskArgumentsFilter().filter(record)
        assert (record.getMessage(), record.exc_text, getattr(record, "data", None)) == once
        return " ".join(map(str, once))

    def test_a_context_without_the_exception_loses_its_text(self):
        context = {"id": "1", "name": "t", "exc": ERROR_TEXT, "traceback": ERROR_TEXT, "return_value": ERROR_TEXT}
        written = self._filtered("celery.app.trace", "Task %(name)s[%(id)s] retry: %(exc)s", (context,), data=context)
        assert "Task t[1] retry: [redacted]" in written
        assert ERROR_TEXT not in written

    def test_a_request_dict_among_other_arguments_is_redacted(self):
        request = {"id": "1", "name": "t", "args": [ARGUMENT], "kwargs": {"k": ARGUMENT}}
        written = self._filtered("celery.worker.strategy", "Couldn't convert ETA %r: %r. Task: %r", (1, 2, request))
        assert ARGUMENT not in written

    def test_an_error_outside_the_task_body_is_redacted(self):
        text = f"RuntimeWarning: Exception raised outside body: ValueError('{ERROR_TEXT}')"
        assert ERROR_TEXT not in self._filtered("py.warnings", "%s", (text,))

    def test_an_odd_task_name_is_redacted(self):
        args = (KeyError(f"x {ARGUMENT}"), "body", {"id": f"{ARGUMENT} y"}, {})
        written = self._filtered("celery.worker.consumer.consumer", "Received unregistered task of type %s.", args)
        assert ARGUMENT not in written

    def test_a_failure_of_the_filter_leaves_the_content_out(self, monkeypatch):
        monkeypatch.setattr(RedactTaskArgumentsFilter, "_redact", lambda self, record: 1 / 0)
        assert self._filtered("celery.app.trace", ERROR_TEXT).startswith("A log line was left out")

    def test_a_message_that_cannot_be_compared_does_not_raise(self):
        class Odd:
            def __eq__(self, other):
                raise RuntimeError(ERROR_TEXT)

            def __str__(self):
                raise RuntimeError(ERROR_TEXT)

        assert self._filtered("celery.worker.request", Odd()).startswith("A log line was left out")

    def test_other_loggers_keep_their_exceptions(self):
        assert ERROR_TEXT in self._filtered("plane.worker", "Failed: %s", (ValueError(ERROR_TEXT),))
