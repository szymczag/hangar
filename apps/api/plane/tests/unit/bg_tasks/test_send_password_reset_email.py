# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The forgotten-password task decides who gets a reset link (FORK.md row 225).

It receives the normalised email and the surface's base URL. A known, active,
non-federated account gets one mail with a valid link; an unknown email, a
federated account, a deactivated account and a service account get none. An
account without a chosen password that is not federated still gets one. The
task never writes the email to the log, even when sending fails.
"""

import inspect
import logging
import smtplib
import uuid
from unittest.mock import patch

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.db import OperationalError
from django.utils.encoding import smart_str
from django.utils.http import urlsafe_base64_decode

from plane.bgtasks import forgot_password_task
from plane.bgtasks.forgot_password_task import send_password_reset_email
from plane.db.models import FederatedIdentity, User
from plane.tests.support.reset_mail import reset_link, reset_link_params

pytestmark = [pytest.mark.unit, pytest.mark.django_db]

SITE = "https://hangar.test"


def _user(email, **fields):
    defaults = {"is_password_autoset": False, "first_name": "Ada"}
    defaults.update(fields)
    user = User.objects.create(email=email, username=uuid.uuid4().hex, **defaults)
    user.set_password("correct-horse-battery-staple-42")
    user.save()
    return user


def _federate(user):
    FederatedIdentity.objects.create(
        user=user,
        provider="google",
        issuer="https://accounts.google.com",
        subject=uuid.uuid4().hex,
        subject_format="",
        email_at_link=user.email,
        last_email=user.email,
    )
    return user


@pytest.fixture
def sent():
    mails = []
    with patch.object(forgot_password_task, "enqueue_rendered_email", side_effect=lambda **kw: mails.append(kw)):
        yield mails


def test_the_task_receives_only_the_email_and_the_site():
    assert list(inspect.signature(send_password_reset_email.run).parameters) == ["email", "current_site"]


def test_a_known_account_gets_one_mail_with_a_valid_link(sent):
    user = _user("task-known@plane.so")

    send_password_reset_email("task-known@plane.so", SITE)

    (mail,) = sent
    assert mail["recipient_email"] == user.email
    assert mail["recipient_user"] == user
    assert mail["template_key"] == "auth.forgot_password"
    assert reset_link(mail).startswith(f"{SITE}/accounts/reset-password/?")
    uidb64, token = reset_link_params(mail)
    assert smart_str(urlsafe_base64_decode(uidb64)) == str(user.id)
    assert PasswordResetTokenGenerator().check_token(user, token)


def test_the_task_normalises_the_email_again(sent):
    _user("task-mixed@plane.so")

    send_password_reset_email("  Task-Mixed@PLANE.so ", SITE)

    assert [mail["recipient_email"] for mail in sent] == ["task-mixed@plane.so"]


def test_an_account_without_a_chosen_password_still_gets_a_link(sent):
    """A magic-code account that is not federated chooses its password this way."""
    _user("task-magic@plane.so", is_password_autoset=True)

    send_password_reset_email("task-magic@plane.so", SITE)

    assert len(sent) == 1


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: "task-nobody@plane.so", id="unknown"),
        pytest.param(lambda: _federate(_user("task-federated@plane.so")).email, id="federated"),
        pytest.param(
            lambda: _federate(_user("task-federated-autoset@plane.so", is_password_autoset=True)).email,
            id="federated-without-password",
        ),
        pytest.param(lambda: _user("task-inactive@plane.so", is_active=False).email, id="inactive"),
        pytest.param(lambda: _user("task-bot@plane.so", is_bot=True).email, id="bot"),
        pytest.param(lambda: "", id="empty"),
    ],
)
def test_no_mail_for_an_account_that_cannot_reset(sent, make):
    email = make()

    with patch.object(forgot_password_task, "generate_password_token") as mint:
        send_password_reset_email(email, SITE)

    assert sent == []
    mint.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        smtplib.SMTPRecipientsRefused({"task-logged@plane.so": (550, b"task-logged@plane.so unknown")}),
        ValueError("task-logged@plane.so"),
    ],
)
def test_a_failing_send_never_logs_the_email(caplog, error):
    _user("task-logged@plane.so")

    with (
        patch.object(forgot_password_task, "enqueue_rendered_email", side_effect=error),
        caplog.at_level(logging.DEBUG),
    ):
        send_password_reset_email("task-logged@plane.so", SITE)

    assert caplog.records, "the failure was not logged"
    logged = caplog.text + "".join(str(r.args) + str(r.exc_info) for r in caplog.records)
    assert "task-logged" not in logged


@pytest.mark.parametrize("email", ["task-quiet@plane.so", "task-nobody@plane.so"])
def test_the_task_logs_nothing_about_the_email_on_success(sent, caplog, email):
    _user("task-quiet@plane.so")

    with caplog.at_level(logging.DEBUG):
        send_password_reset_email(email, SITE)

    assert email not in caplog.text
    assert all(email not in str(r.args) for r in caplog.records)


def test_a_database_error_is_retried_without_the_email(caplog):
    with (
        patch.object(User.objects, "filter", side_effect=OperationalError("db down")),
        caplog.at_level(logging.DEBUG),
        pytest.raises(OperationalError),
    ):
        send_password_reset_email.run("task-retry@plane.so", SITE)

    assert "task-retry" not in caplog.text


def test_a_link_queued_before_the_upgrade_is_still_delivered(sent):
    """Messages already in the broker under the earlier task name keep working."""
    forgot_password_task.forgot_password("Ada", "task-legacy@plane.so", "MQ", "tok", SITE)

    (mail,) = sent
    assert mail["recipient_email"] == "task-legacy@plane.so"
    assert reset_link_params(mail) == ("MQ", "tok")
