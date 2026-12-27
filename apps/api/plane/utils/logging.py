# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging
import logging.handlers as handlers
import os
import re
import socket
import time
import traceback
from contextvars import ContextVar

from amqp.exceptions import AMQPError
from billiard.einfo import ExceptionInfo, ExceptionWithTraceback, RemoteTraceback
from billiard.exceptions import TimeLimitExceeded, WorkerLostError

from plane.utils.db_error_redaction import DATABASE_ERRORS, describe_database_error


class SizedTimedRotatingFileHandler(handlers.TimedRotatingFileHandler):
    """
    Handler for logging to a set of files, which switches from one file
    to the next when the current file reaches a certain size, or at certain
    timed intervals
    """

    def __init__(
        self,
        filename,
        maxBytes=0,
        backupCount=0,
        encoding=None,
        delay=0,
        when="h",
        interval=1,
        utc=False,
    ):
        handlers.TimedRotatingFileHandler.__init__(self, filename, when, interval, backupCount, encoding, delay, utc)
        self.maxBytes = maxBytes

    def shouldRollover(self, record):
        """
        Determine if rollover should occur.

        Basically, see if the supplied record would cause the file to exceed
        the size limit we have.
        """
        if self.stream is None:  # delay was set...
            self.stream = self._open()
        if self.maxBytes > 0:  # are we rolling over?
            msg = "%s\n" % self.format(record)
            # due to non-posix-compliant Windows feature
            self.stream.seek(0, 2)
            if self.stream.tell() + len(msg) >= self.maxBytes:
                return 1
        t = int(time.time())
        if t >= self.rolloverAt:
            return 1
        return 0


# What the broker says when it closes a connection or a channel names a user, a
# queue or a virtual host. With other codes (501, a frame error) it can quote a
# frame, so those are named by their first word only.
BROKER_REPLIES = (320, 403, 404, 405, 406, 530)
BROKER_REPLY = re.compile(r"([A-Z_]+) - .*", re.DOTALL)
# billiard's and Celery's own texts for a lost process; Celery also wraps any other error's text.
LOST_PROCESS = re.compile(
    r"Worker exited prematurely: (signal \d+( \(\w+\))?|exitcode \w+) Job: \d+\.|Could not start worker processes"
)
SAFE_NAME = re.compile(r"[\w.:-]{1,200}")
REDACTED = "[redacted]"


def _error_reason(exc):
    """The part of an exception's text that cannot hold a value from a task, or ""."""
    if isinstance(exc, WorkerLostError):
        return str(exc) if LOST_PROCESS.fullmatch(str(exc)) else ""
    if isinstance(exc, AMQPError):
        reply = BROKER_REPLY.fullmatch(str(exc.reply_text))
        if not reply or not exc.method_sig:
            return ""
        return exc.reply_text if exc.reply_code in BROKER_REPLIES else reply[1]
    if isinstance(exc, socket.gaierror):
        return next((name for name in dir(socket) if name[:4] == "EAI_" and getattr(socket, name) == exc.errno), "")
    if isinstance(exc, OSError) and isinstance(exc.errno, int):
        return os.strerror(exc.errno)
    return ""


def _describe_one(exc):
    if isinstance(exc, DATABASE_ERRORS):
        return describe_database_error(exc)
    reason = _error_reason(exc)
    return f"{type(exc).__name__} ({reason})" if reason else type(exc).__name__


def _error_chain(exc):
    """``exc`` and what it was raised from, without billiard's text copies of a traceback."""
    chain = []
    while exc is not None and not any(item is exc for item in chain):
        if isinstance(exc, (ExceptionWithTraceback, ExceptionInfo)):
            exc = exc.exc if isinstance(exc, ExceptionWithTraceback) else exc.exception
            continue
        if isinstance(exc, RemoteTraceback):
            break
        chain.append(exc)
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return chain


def describe_error(exc):
    """The types of ``exc`` and its causes. An exception's text can quote anything, so it is left out."""
    return " from ".join(_describe_one(item) for item in _error_chain(exc))


def _describe_traceback(exc, tb):
    parts = []
    for item in _error_chain(exc):
        frames = "".join(traceback.format_tb(item.__traceback__ if parts else tb or item.__traceback__))
        parts.append(f"Traceback (most recent call last):\n{frames}{_describe_one(item)}")
    return "\n\nwhich led to:\n\n".join(reversed(parts))


class Description(str):
    """A described exception, which ``%r`` prints without quotes."""

    __repr__ = str.__str__


class RedactedContext(dict):
    """A task context that went through the filter; the next handler leaves it as it is."""


# The task whose failure the worker's main process is handling (plane/utils/celery_request.py).
failing_task = ContextVar("failing_task", default=None)


class RedactTaskArgumentsFilter(logging.Filter):
    """Keep Celery task arguments and exception texts out of the worker's log.

    Celery hands the context of its "received", "succeeded" and failure lines to
    handlers as ``extra={"data": {...}}``, and a JSON formatter writes every
    extra field. That context carries the task's ``args`` and ``kwargs``: for
    ``forgot_password``, ``magic_link``, ``send_email_update_magic_code`` and the
    invitation tasks those are a password-reset token, a sign-in code, an
    e-mail-change code or a join token, at INFO, readable by anyone with access
    to the container logs. The task name and id stay, so a line can still be
    traced; the arguments never reach the record that is formatted.

    The worker's consumer also logs a message it cannot run -- a task name it
    does not register (an API newer than the worker), an invalid or undecodable
    message, or one for no known destination -- with the whole message body,
    headers (``argsrepr``/``kwargsrepr``) and delivery info in the text itself.
    Those lines are rewritten to name only the task or the error type. To apply
    to every handler, including Celery's own, the filter must also sit on the
    ``celery.worker.consumer.consumer`` logger (``install_consumer_redaction``).

    An exception's text can quote an argument, an address or a link, and no rule
    tells which part. On Celery's own loggers an exception is therefore written
    as its type and causes (``describe_error``) and its traceback as stack frames.
    """

    REDACTED = REDACTED
    FIELDS = ("args", "kwargs")
    # What a line of Celery's keeps of its task context.
    CONTEXT_KEPT = ("id", "name", "hostname", "description", "internal", "runtime", "eta")
    LIBRARIES = ("celery", "kombu", "amqp", "multiprocessing", "django_celery_beat")

    # Celery's consumer templates (celery.worker.consumer.consumer), matched by
    # their opening words, and what each line becomes.
    CONSUMER_LINES = (
        (
            "Received unregistered task of type",
            "Received unregistered task of type %s[%s]. The message has been ignored and discarded; "
            "its body, headers and delivery info are redacted.",
            "name",
        ),
        (
            "Received invalid task message",
            "Received invalid task message (%s). The message has been ignored and discarded; its body is redacted.",
            "type",
        ),
        (
            "Can't decode message body",
            "Can't decode message body (%s); its headers and body are redacted.",
            "type",
        ),
        (
            "Received and deleted unknown message",
            "Received and deleted unknown message; its contents are redacted.",
            None,
        ),
    )

    def _redact_consumer_line(self, record):
        if not isinstance(record.msg, str):
            return
        for prefix, template, keep in self.CONSUMER_LINES:
            if not record.msg.startswith(prefix):
                continue
            if record.msg == template:  # rewritten for an earlier handler
                return
            first = record.args[0] if isinstance(record.args, tuple) and record.args else None
            if keep == "name":
                # The KeyError Celery passes holds the unregistered task name.
                name = first.args[0] if isinstance(first, KeyError) and first.args else first
                headers = record.args[2] if isinstance(record.args, tuple) and len(record.args) > 2 else None
                task_id = headers.get("id") if isinstance(headers, dict) else None
                args = tuple(
                    value if isinstance(value, str) and SAFE_NAME.fullmatch(value) else self.REDACTED
                    for value in (name, task_id)
                )
            elif keep == "type":
                args = (type(first).__name__,)
            else:
                args = ()
            record.msg = template
            record.args = args
            # The traceback repeats the exception, which can quote the body.
            record.exc_info = None
            record.exc_text = None
            return

    def _redact_context(self, context, from_library, error=None):
        if not isinstance(context, dict) or isinstance(context, RedactedContext):
            return context
        if from_library and any(key in context for key in (*self.FIELDS, "exc", "traceback", "return_value")):
            kept = {key: value for key, value in context.items() if key in self.CONTEXT_KEPT}
            hidden = {key: self.REDACTED for key in (*self.FIELDS, "exc", "return_value") if key in context}
            if "exc" in context and error is not None:
                hidden["exc"] = describe_error(error)
            return RedactedContext(kept | hidden)
        if any(field in context for field in self.FIELDS):
            return {key: (self.REDACTED if key in self.FIELDS else value) for key, value in context.items()}
        return context

    def _redact_errors(self, record):
        if isinstance(record.msg, BaseException):
            record.msg, record.args = describe_error(record.msg), ()
        elif str(record.msg).startswith("Task handler raised error") and failing_task.get():
            # Celery's line for a lost worker process does not say which task it ran.
            record.msg = "Task %s[%s] failed: %r"
            record.args = (*failing_task.get(), *record.args)
        if isinstance(record.args, tuple):
            record.args = tuple(
                Description(describe_error(arg))
                if isinstance(arg, (BaseException, ExceptionInfo))
                else self._redact_context(arg, True)
                for arg in record.args
            )
        if record.exc_info and str(record.msg).startswith("consumer: Connection to broker lost"):
            # The reason says it all. The frames are Celery's and would repeat at each attempt.
            record.msg, record.args = "%s Reason: %s", (record.msg.strip(), describe_error(record.exc_info[1]))
            record.exc_info = record.exc_text = None
        if record.exc_info:
            _, error, tb = record.exc_info
            record.exc_text = _describe_traceback(error, tb) if error is not None else None
            record.exc_info = None

    def _redact(self, record):
        self._redact_consumer_line(record)
        from_library = record.name.split(".")[0] in self.LIBRARIES
        error = record.exc_info[1] if record.exc_info else None
        if hasattr(record, "data"):
            record.data = self._redact_context(record.data, from_library, error)
        # The same dict is also the %-format mapping of these lines.
        record.args = self._redact_context(record.args, from_library, error)
        if from_library:
            self._redact_errors(record)
        elif record.name == "py.warnings" and "Exception raised outside body" in record.getMessage():
            record.msg, record.args = "Exception raised outside body of a task; its text is redacted.", ()

    def filter(self, record):
        try:
            # At a hard time limit Celery has already written a line that names the task.
            if (
                record.msg == "Task handler raised error: %r"
                and record.exc_info
                and record.exc_info[0] is TimeLimitExceeded
            ):
                return False
            self._redact(record)
        except Exception as error:  # noqa: BLE001 - a log filter must never raise, nor let the line through
            record.msg, record.args = "A log line was left out: redaction failed with %s", (type(error).__name__,)
            record.exc_info = record.exc_text = None
            record.__dict__.pop("data", None)
        return True


class RepeatedLineFilter(logging.Filter):
    """Write the same retry line of the consumer at most once a minute.

    When RabbitMQ refuses the virtual host, the consumer tries again several times
    a second. Lines of attempts with a wait between them ("Trying again in ...")
    all pass. On the logger, not a handler, so that every format has the same lines.
    """

    SECONDS = 60
    REMEMBERED = 20

    def __init__(self):
        super().__init__()
        self.written = {}

    def filter(self, record):
        if not str(record.msg).startswith(("consumer: Cannot connect", "Frequent restarts detected")):
            return True
        text = record.getMessage()
        if "Trying again in" in text:
            return True
        now = time.monotonic()
        if text in self.written and now - self.written[text] < self.SECONDS:
            return False
        self.written.pop(text, None)
        if len(self.written) >= self.REMEMBERED:
            del self.written[next(iter(self.written))]  # the oldest
        self.written[text] = now
        return True


CONSUMER_LOGGER = "celery.worker.consumer.consumer"


def install_consumer_redaction():
    """Put the redaction and repetition filters on the logger the worker consumer writes to.

    A logger filter runs before any handler sees the record, so Celery's own
    console handler gets the redacted line too. Idempotent.
    """
    consumer_logger = logging.getLogger(CONSUMER_LOGGER)
    if not any(isinstance(existing, RedactTaskArgumentsFilter) for existing in consumer_logger.filters):
        consumer_logger.addFilter(RedactTaskArgumentsFilter())
        # After the redaction, so that it only compares and keeps redacted lines.
        consumer_logger.addFilter(RepeatedLineFilter())
    return consumer_logger


def install_task_redaction(*loggers):
    """Put the redaction filter on loggers and on the handlers they already have. Idempotent."""
    for logger in loggers:
        for target in (logger, *logger.handlers):
            if not any(isinstance(existing, RedactTaskArgumentsFilter) for existing in target.filters):
                target.addFilter(RedactTaskArgumentsFilter())
