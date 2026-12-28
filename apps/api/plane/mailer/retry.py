# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Trying account mail again after the mail server could not be reached (#784).

The text of clear account mail is never stored, so its task has to run again.
Lines written here name the task and the error only: no address, code or link.
"""

import logging

from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import RedisError

from .exceptions import MailRetryableError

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


def retry_account_mail(task, error, delays=RETRY_DELAYS):
    """Run ``task`` again if ``error`` (a MailerError) allows it, or log that the mail is lost.

    Only MailRetryableError allows it: the server did not accept the message.
    """
    retries = task.request.retries
    if isinstance(error, MailRetryableError) and retries < len(delays) and not task.request.called_directly:
        raise task.retry(exc=error, countdown=delays[retries])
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
