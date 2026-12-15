# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Database errors are logged by type and object names, never by message.

A database error's message and its DETAIL line quote the statement's values: a
NOT NULL or CHECK violation prints the whole rejected row ("Failing row contains
..."), a unique violation the duplicated key. On the users table that row holds
the password hash. Logs therefore carry only the error type and the constraint,
table and column names Postgres reports (``diag``), plus the stack frames, which
hold source lines and no values.

``describe_database_error`` is the one rendering. ``log_exception`` and code that
interpolates an exception into a message use it (``loggable_error``), and
``RedactDatabaseErrorFilter`` applies it to every record a configured handler
writes, including tracebacks attached with ``exc_info``.
"""

import logging
import traceback

from django.db import Error as DjangoDatabaseError

try:
    from psycopg import Error as PsycopgError
except ImportError:  # pragma: no cover - psycopg is a project dependency
    PsycopgError = DjangoDatabaseError

DATABASE_ERRORS = (DjangoDatabaseError, PsycopgError)
DIAG_NAMES = (("constraint", "constraint_name"), ("table", "table_name"), ("column", "column_name"))


def database_error(exc):
    """The database error ``exc`` is or was raised from, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, DATABASE_ERRORS):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def describe_database_error(exc):
    """``IntegrityError (constraint ..., table ..., column ...)``, without the message."""
    diag = getattr(exc, "diag", None) or getattr(exc.__cause__, "diag", None)
    names = []
    for label, attribute in DIAG_NAMES:
        value = getattr(diag, attribute, None) if diag is not None else None
        if value:
            names.append(f"{label} {value}")
    return f"{type(exc).__name__} ({', '.join(names)})" if names else type(exc).__name__


def loggable_error(exc):
    """Text for interpolating ``exc`` into a log message."""
    found = database_error(exc)
    if found is None:
        return str(exc)
    if found is exc:
        return describe_database_error(exc)
    return f"{type(exc).__name__} from {describe_database_error(found)}"


def redacted_traceback(exc):
    """The stack frames of ``exc`` and its description, without any message."""
    frames = "".join(traceback.format_tb(exc.__traceback__))
    return f"Traceback (most recent call last):\n{frames}{loggable_error(exc)}"


# Celery's task lines pass their context as one dict, both as the %-format
# mapping and as ``extra={"data": ...}``; these keys hold the exception's repr
# and the formatted traceback.
CONTEXT_EXCEPTION_KEYS = ("exc", "traceback")
# What Postgres appends to an error that quotes values; a context that carries it
# without an exception to describe is replaced whole.
DETAIL_MARKER = "DETAIL:"
REDACTED_DETAIL = "[database error redacted]"
TRACE_LOGGER = "celery.app.trace"


def _safe_text(value):
    try:
        return loggable_error(value)
    except Exception:  # noqa: BLE001 - a log filter must never raise
        return f"<{type(value).__name__}>"


class RedactDatabaseErrorFilter(logging.Filter):
    """Rewrite a record that carries a database error so it names it only.

    Covers the exception passed as the message (``logger.exception(e)``), as a
    %-format argument, attached as ``exc_info``, and the ``exc`` and
    ``traceback`` entries of a Celery task context (the %-format mapping and
    ``extra["data"]``). The traceback keeps its frames; the formatter's cached
    text is replaced, so a handler that formatted the record earlier cannot
    leak it here.
    """

    def _redact_context(self, context, error):
        if not isinstance(context, dict) or not any(key in context for key in CONTEXT_EXCEPTION_KEYS):
            return context
        if error is not None:
            replacement = {"exc": _safe_text(error), "traceback": redacted_traceback(error)}
        elif any(DETAIL_MARKER in str(context.get(key, "")) for key in CONTEXT_EXCEPTION_KEYS):
            replacement = dict.fromkeys(CONTEXT_EXCEPTION_KEYS, REDACTED_DETAIL)
        else:
            return context
        return {key: (replacement[key] if key in replacement else value) for key, value in context.items()}

    def filter(self, record):
        if isinstance(record.msg, BaseException) and database_error(record.msg) is not None:
            record.msg = _safe_text(record.msg)
        if isinstance(record.args, tuple) and any(
            isinstance(arg, BaseException) and database_error(arg) is not None for arg in record.args
        ):
            record.args = tuple(_safe_text(arg) if isinstance(arg, BaseException) else arg for arg in record.args)
        exc_info = record.exc_info
        error = None
        if exc_info and exc_info[1] is not None:
            error = database_error(exc_info[1])
            if error is not None:
                error = exc_info[1]
                record.exc_info = None
                record.exc_text = redacted_traceback(error)
        record.args = self._redact_context(record.args, error)
        if hasattr(record, "data"):
            record.data = self._redact_context(record.data, error)
        return True


def install_database_error_redaction(*loggers):
    """Put the filter on loggers and on the handlers they already have.

    A logger filter runs before any of its handlers formats the record; a
    handler filter covers records that propagate to it from other loggers.
    Idempotent.
    """
    for logger in loggers:
        targets = [logger, *logger.handlers]
        for target in targets:
            if not any(isinstance(existing, RedactDatabaseErrorFilter) for existing in target.filters):
                target.addFilter(RedactDatabaseErrorFilter())
