# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Transport contracts."""

from dataclasses import dataclass
from functools import wraps

from ..exceptions import MailerError


@dataclass(frozen=True)
class TransportReceipt:
    provider_message_id: str = ""


def without_provider_answer(send):
    """Raise the mail errors of ``send`` without the exceptions that led to them.

    Those can quote what the provider answered, and every traceback prints them.
    The error's own text has to say what an operator needs.
    """

    @wraps(send)
    def wrapper(*args, **kwargs):
        try:
            return send(*args, **kwargs)
        except MailerError as exc:
            error = exc
        # Outside the except block, so that Python does not attach a context again.
        error.__cause__ = error.__context__ = None
        raise error

    return wrapper
