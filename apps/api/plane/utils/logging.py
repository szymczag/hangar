# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging
import logging.handlers as handlers
import time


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


class RedactTaskArgumentsFilter(logging.Filter):
    """Keep Celery task arguments out of the worker's JSON log.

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
    """

    REDACTED = "[redacted]"
    FIELDS = ("args", "kwargs")

    # Celery's consumer templates (celery.worker.consumer.consumer), matched by
    # their opening words, and what each line becomes.
    CONSUMER_LINES = (
        (
            "Received unregistered task of type",
            "Received unregistered task of type %s. The message has been ignored and discarded; "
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
            first = record.args[0] if isinstance(record.args, tuple) and record.args else None
            if keep == "name":
                # The KeyError Celery passes holds the unregistered task name.
                name = first.args[0] if isinstance(first, KeyError) and first.args else first
                args = (str(name) if isinstance(name, str) else type(first).__name__,)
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

    def filter(self, record):
        self._redact_consumer_line(record)
        data = getattr(record, "data", None)
        if isinstance(data, dict) and any(field in data for field in self.FIELDS):
            record.data = {key: (self.REDACTED if key in self.FIELDS else value) for key, value in data.items()}
        # The same dict is also the %-format mapping of these lines.
        if isinstance(record.args, dict) and any(field in record.args for field in self.FIELDS):
            record.args = {
                key: (self.REDACTED if key in self.FIELDS else value) for key, value in record.args.items()
            }
        return True


CONSUMER_LOGGER = "celery.worker.consumer.consumer"


def install_consumer_redaction():
    """Put the redaction filter on the logger the worker consumer writes to.

    A logger filter runs before any handler sees the record, so Celery's own
    console handler gets the redacted line too. Idempotent.
    """
    consumer_logger = logging.getLogger(CONSUMER_LOGGER)
    if not any(isinstance(existing, RedactTaskArgumentsFilter) for existing in consumer_logger.filters):
        consumer_logger.addFilter(RedactTaskArgumentsFilter())
    return consumer_logger
