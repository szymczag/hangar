# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Capture the forgotten-password task and the reset mail it sends.

The request enqueues ``send_password_reset_email`` for every valid email; the
task decides who gets a mail. ``reset_mail()`` turns mail delivery on for both
forgot-password views, records every enqueue, runs the task in-process when
asked to, and records each reset mail handed to the mailer.
"""

import html
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from plane.bgtasks import forgot_password_task

APP_VIEWS = "plane.authentication.views.app.password_management"
SPACE_VIEWS = "plane.authentication.views.space.password_management"


@dataclass
class ResetMail:
    enqueued: list = field(default_factory=list)
    sent: list = field(default_factory=list)

    @property
    def recipients(self):
        return [mail["recipient_email"] for mail in self.sent]


def reset_link(mail):
    """The reset link in a captured mail's HTML body, as the recipient would follow it."""
    match = re.search(r'href="([^"]*uidb64=[^"]*)"', mail["html_body"])
    assert match, "the reset mail carries no reset link"
    return html.unescape(match.group(1))


def reset_link_params(mail):
    """The ``uidb64`` and ``token`` of the reset link in a captured mail."""
    query = parse_qs(urlsplit(reset_link(mail)).query)
    return query["uidb64"][0], query["token"][0]


@contextmanager
def reset_mail(run_task=True):
    captured = ResetMail()

    def delay(*args, **kwargs):
        captured.enqueued.append((args, kwargs))
        if run_task:
            forgot_password_task.send_password_reset_email(*args, **kwargs)

    def enqueue(**kwargs):
        captured.sent.append(kwargs)

    with (
        patch(f"{APP_VIEWS}.is_email_delivery_configured", return_value=True),
        patch(f"{SPACE_VIEWS}.is_email_delivery_configured", return_value=True),
        patch.object(forgot_password_task.send_password_reset_email, "delay", side_effect=delay),
        patch.object(forgot_password_task, "enqueue_rendered_email", side_effect=enqueue),
    ):
        yield captured
