# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Trying account mail again after the mail server could not be reached (#784).

The text of clear account mail is never stored, so its task has to run again.
Lines written here name the task and the error only: no address, code or link.
"""

import logging
from random import uniform

from django.conf import settings
from django.core.cache import cache
from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import RedisError

from plane.license.utils.instance_value import get_email_configuration

from .exceptions import MailRetryableError, MailServerSilentError
from .tokens import email_idempotency_token

logger = logging.getLogger("plane.worker")

# Seconds before each new attempt: under eight minutes in all, because a code is
# valid for ten. One wait must stay well below 30 minutes, after which RabbitMQ
# takes a waiting message back. Not longer than the tasks' max_retries (5).
RETRY_DELAYS = (10, 30, 60, 120, 240)
# For mail without a code that is still worth having hours later: invitations,
# "added to a project", and notices about a changed address or a deactivated
# account. More than three hours in all, well inside CLEAR_RETRY_WINDOW. Such a
# task needs max_retries=len(LONG_RETRY_DELAYS), and has to check before every
# attempt that what it says is still true.
LONG_RETRY_DELAYS = (*RETRY_DELAYS, 600, *[900] * 12)

# How long waiting mail leaves a mail server alone that did not answer in time.
SILENCE_SECONDS = 180


def _silence_key():
    """Names the configured server, so that a changed configuration starts anew."""
    host, _user, _password, port, use_tls, use_ssl, _sender = get_email_configuration()
    server = (settings.EMAIL_PROVIDER, settings.EMAIL_SES_REGION, host, port, use_tls, use_ssl)
    return f"mail_server_silent:{email_idempotency_token('mail-server', *server)}"


def wait_for_mail_server(task, delays=RETRY_DELAYS):
    """Raise MailRetryableError if the mail server was silent a moment ago. Call it right before sending.

    An attempt at a server that takes the connection and never answers holds a
    worker process until the time-out. With hundreds of waiting mails nothing else
    would run, and RabbitMQ would take messages back that wait too long. So one
    attempt finds out and the others go straight to their next wait, until the time
    is up or a mail gets through (``end_silence``).

    Somebody waits for mail with the short schedule: its first two attempts and the
    last one are always made. One slow answer of a healthy server then costs a code
    seconds, not minutes. The last attempts with the long schedule would all come
    together, so they are not exempt.
    """
    retries = task.request.retries
    if task.request.called_directly or (delays == RETRY_DELAYS and retries in (0, 1, len(delays))):
        return
    try:
        silent = cache.get(_silence_key())
    except (RedisError, ConnectionInterrupted):
        return
    if silent:
        raise MailRetryableError("The mail server did not answer another attempt a moment ago")


def _remember_silence():
    try:
        cache.set(_silence_key(), 1, timeout=SILENCE_SECONDS)
    except (RedisError, ConnectionInterrupted):
        pass


def end_silence():
    """The server took a mail. Never raises: an error now would send that mail again.

    Only a sent mail counts. A refusal does not hold a process, and "try again later"
    is what an overloaded server says between its silences.
    """
    try:
        cache.delete(_silence_key())
    except Exception as exc:  # noqa: BLE001 - see above; the note ends by itself after SILENCE_SECONDS
        logger.warning("Email sent, but the note about a silent mail server stays for now: %s", type(exc).__name__)


def _wait(seconds):
    """Long waits are up to a fifth shorter, so that waiting mails do not all come due together."""
    return seconds if seconds < 600 else int(seconds * uniform(0.8, 1))


def retry_account_mail(task, error, delays=RETRY_DELAYS):
    """Run ``task`` again if ``error`` (a MailerError) allows it, or log that the mail is lost.

    Only MailRetryableError allows it: the server did not accept the message.
    """
    if isinstance(error, MailServerSilentError):
        _remember_silence()
    retries = task.request.retries
    if isinstance(error, MailRetryableError) and retries < len(delays) and not task.request.called_directly:
        raise task.retry(exc=error, countdown=_wait(delays[retries]))
    logger.error("Account email not sent: %s, attempt %d, %s: %s", task.name, retries + 1, type(error).__name__, error)


def log_outdated_mail(task):
    logger.warning(
        "Account email not sent: %s, attempt %d, it is no longer valid",
        task.name,
        task.request.retries + 1,
    )


def code_store(call, *args, **kwargs):
    """``call(...)`` on Valkey. When Valkey does not answer, the mail can be tried again."""
    try:
        return call(*args, **kwargs)
    except (RedisError, ConnectionInterrupted) as exc:
        raise MailRetryableError("The state of the code or link is not available") from exc
