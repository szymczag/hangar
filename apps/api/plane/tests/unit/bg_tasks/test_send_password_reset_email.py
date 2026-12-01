# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The forgotten-password task decides who gets a reset link (FORK.md row 225).

It receives the normalised email and the surface (``app`` or ``space``) and
reads the link base from settings; a message naming another surface is
dropped. A known, non-deactivated, non-federated account gets one mail with a
valid link; an unknown email, a federated account, a deactivated account and a
service account get none. An account without a chosen password that is not
federated, and a provisioned account that has not signed in, still get one. A
retry of one task sends one mail. The task never writes the email to the log.
"""

import inspect
import logging
import smtplib
import uuid
from unittest.mock import patch

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.db import OperationalError
from django.test import override_settings
from django.utils import timezone
from django.utils.encoding import smart_str
from django.utils.http import urlsafe_base64_decode

from plane.bgtasks import forgot_password_task
from plane.authentication.utils.password_reset import reset_site
from plane.bgtasks.forgot_password_task import send_password_reset_email
from plane.db.models import EmailOutbox, FederatedIdentity, User
from plane.mailer.transports import TransportReceipt
from plane.tests.unit.mailer.test_service import SECURE_SETTINGS
from plane.tests.support.reset_mail import reset_link, reset_link_params

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def sites():
    with SITES:
        yield


SITE = "https://hangar.test"
SPACE_SITE = "https://hangar.test/spaces/"
SITES = override_settings(WEB_URL=SITE, APP_BASE_URL=SITE, SPACE_BASE_URL=None, SPACE_BASE_PATH="/spaces/")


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
    assert list(inspect.signature(send_password_reset_email.run).parameters) == ["email", "surface"]


def test_a_known_account_gets_one_mail_with_a_valid_link(sent):
    user = _user("task-known@plane.so")

    send_password_reset_email("task-known@plane.so", "app")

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

    send_password_reset_email("  Task-Mixed@PLANE.so ", "app")

    assert [mail["recipient_email"] for mail in sent] == ["task-mixed@plane.so"]


def test_an_account_without_a_chosen_password_still_gets_a_link(sent):
    """A magic-code account that is not federated chooses its password this way."""
    _user("task-magic@plane.so", is_password_autoset=True)

    send_password_reset_email("task-magic@plane.so", "app")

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
        pytest.param(
            lambda: _user("task-inactive@plane.so", is_active=False, last_logout_time=timezone.now()).email,
            id="deactivated",
        ),
        pytest.param(lambda: _user("task-bot@plane.so", is_bot=True).email, id="bot"),
        pytest.param(lambda: "", id="empty"),
    ],
)
def test_no_mail_for_an_account_that_cannot_reset(sent, make):
    email = make()

    with patch.object(forgot_password_task, "generate_password_token") as mint:
        send_password_reset_email(email, "app")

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
        send_password_reset_email("task-logged@plane.so", "app")

    assert caplog.records, "the failure was not logged"
    logged = caplog.text + "".join(str(r.args) + str(r.exc_info) for r in caplog.records)
    assert "task-logged" not in logged


@pytest.mark.parametrize("email", ["task-quiet@plane.so", "task-nobody@plane.so"])
def test_the_task_logs_nothing_about_the_email_on_success(sent, caplog, email):
    _user("task-quiet@plane.so")

    with caplog.at_level(logging.DEBUG):
        send_password_reset_email(email, "app")

    assert email not in caplog.text
    assert all(email not in str(r.args) for r in caplog.records)


def test_a_database_error_is_retried_without_the_email(caplog):
    with (
        patch.object(User.objects, "filter", side_effect=OperationalError("db down")),
        caplog.at_level(logging.DEBUG),
        pytest.raises(OperationalError),
    ):
        send_password_reset_email.run("task-retry@plane.so", "app")

    assert "task-retry" not in caplog.text


def test_a_provisioned_account_that_has_not_signed_in_gets_a_link(sent):
    """Inactive without a logout is not deactivated; sign-in would activate it."""
    _user("task-provisioned@plane.so", is_active=False)

    send_password_reset_email("task-provisioned@plane.so", "app")

    assert len(sent) == 1


@pytest.mark.parametrize("surface,base", [("app", SITE), ("space", SPACE_SITE)])
def test_the_link_base_comes_from_settings_for_the_surface(sent, surface, base):
    _user("task-surface@plane.so")

    send_password_reset_email("task-surface@plane.so", surface)

    (mail,) = sent
    assert reset_link(mail).startswith(f"{base.rstrip('/')}/accounts/reset-password/?")


@pytest.mark.parametrize("surface", ["https://evil.example", "admin", "", None, ["app"]])
def test_an_unknown_surface_drops_the_message(sent, caplog, surface):
    _user("task-dropped@plane.so")

    with patch.object(User.objects, "filter") as lookup, caplog.at_level(logging.DEBUG):
        send_password_reset_email("task-dropped@plane.so", surface)

    assert sent == []
    lookup.assert_not_called()
    assert "surface not recognised" in caplog.text
    assert "task-dropped" not in caplog.text


@pytest.mark.parametrize("surface", ["app", "space"])
def test_a_surface_without_a_configured_base_drops_the_message(sent, caplog, surface):
    _user("task-nobase@plane.so")

    with (
        override_settings(WEB_URL=None, APP_BASE_URL=None, SPACE_BASE_URL=None),
        patch.object(User.objects, "filter") as lookup,
        caplog.at_level(logging.DEBUG),
    ):
        assert reset_site(surface) is None
        send_password_reset_email("task-nobase@plane.so", surface)

    assert sent == []
    lookup.assert_not_called()
    assert "base URL not configured" in caplog.text
    assert "surface not recognised" not in caplog.text
    assert "task-nobase" not in caplog.text


@pytest.mark.parametrize("surface", ["https://evil.example", None])
def test_reset_site_returns_none_for_an_unrecognised_surface(surface):
    assert reset_site(surface) is None


def test_the_compatibility_task_says_why_it_drops_a_message(sent, caplog):
    args, _ = _legacy_args(_user("task-legacy-why@plane.so"))
    with caplog.at_level(logging.DEBUG):
        forgot_password_task.forgot_password(*args[:4], "https://evil.example")
        with override_settings(WEB_URL=None, APP_BASE_URL=None, SPACE_BASE_URL=None):
            forgot_password_task.forgot_password(*args)

    assert sent == []
    messages = [r.getMessage() for r in caplog.records if "dropped" in r.getMessage()]
    assert messages == [
        "Password reset task dropped: surface not recognised",
        "Password reset task dropped: base URL not configured",
    ]


def test_the_link_query_is_encoded(sent):
    _user("task+tag@plane.so")

    send_password_reset_email("task+tag@plane.so", "app")

    (mail,) = sent
    assert "email=task%2Btag%40plane.so" in reset_link(mail)


def test_the_idempotency_key_is_stable_for_one_task_and_differs_between_tasks(sent):
    _user("task-idem@plane.so")

    send_password_reset_email.apply(args=("task-idem@plane.so", "app"), task_id="task-a")
    send_password_reset_email.apply(args=("task-idem@plane.so", "app"), task_id="task-a")
    send_password_reset_email.apply(args=("task-idem@plane.so", "app"), task_id="task-b")

    keys = [mail["idempotency_key"] for mail in sent]
    assert keys[0] == keys[1] != keys[2]
    assert "task-idem" not in "".join(keys)


@pytest.mark.django_db(transaction=True)
def test_a_retry_after_the_outbox_write_sends_no_second_mail():
    """The database fails after the outbox row is written; the retry finds that row and sends nothing more."""
    user = _user("task-retry-outbox@plane.so")
    real_enqueue = forgot_password_task.enqueue_rendered_email
    results = []

    def write_then_fail(**kwargs):
        results.append(real_enqueue(**kwargs))
        if len(results) == 1:
            raise OperationalError("connection lost after the write")
        return results[-1]

    with (
        SECURE_SETTINGS,
        # The reset template is larger than the mailer tests' payload cap.
        override_settings(EMAIL_MAX_STORED_PAYLOAD_BYTES=1_000_000),
        patch("plane.mailer.service._configured_sender", return_value="Hangar <hello@hangar.example.com>"),
        patch("plane.mailer.service.get_transport") as get_transport,
        patch("plane.bgtasks.email_delivery_task.deliver_email_outbox.delay"),
        patch.object(forgot_password_task, "enqueue_rendered_email", side_effect=write_then_fail),
    ):
        get_transport.return_value.send.return_value = TransportReceipt("ses-reset-message")
        send_password_reset_email.apply(args=(user.email, "app"), task_id="retry-task-1")

    assert len(results) == 2, "the task was not retried"
    assert results[0].outbox_id == results[1].outbox_id
    assert EmailOutbox.objects.filter(template_key="auth.forgot_password", recipient_email=user.email).count() == 1
    assert get_transport.return_value.send.call_count <= 1


# -- The compatibility task ---------------------------------------------------


def _legacy_args(user, site=SITE):
    uidb64, token = forgot_password_task.generate_password_token(user)
    return ("Ada", user.email, uidb64, token, site), (uidb64, token)


def test_a_link_queued_before_the_upgrade_is_still_delivered(sent):
    """Messages already in the broker under the earlier task name keep working."""
    user = _user("task-legacy@plane.so")
    args, params = _legacy_args(user)

    forgot_password_task.forgot_password(*args)

    (mail,) = sent
    assert mail["recipient_email"] == "task-legacy@plane.so"
    assert mail["recipient_user"] == user
    assert reset_link_params(mail) == params


def test_the_compatibility_task_names_its_removal_release():
    assert forgot_password_task.LEGACY_FORGOT_PASSWORD_TASK_REMOVED_IN == "0.10.0"
    assert "0.10.0" in forgot_password_task.forgot_password.__doc__


def test_the_compatibility_task_does_not_take_a_foreign_link_base(sent):
    args, _ = _legacy_args(_user("task-legacy-site@plane.so"), site="https://evil.example")

    forgot_password_task.forgot_password(*args)

    assert sent == []


@pytest.mark.parametrize("kind", ["federated", "deactivated", "other-email"])
def test_the_compatibility_task_applies_the_same_eligibility(sent, kind):
    user = _user(f"task-legacy-{kind}@plane.so")
    if kind == "federated":
        _federate(user)
    elif kind == "deactivated":
        user.is_active = False
        user.last_logout_time = timezone.now()
        user.save()
    args, _ = _legacy_args(user)
    if kind == "other-email":
        args = (args[0], "someone-else@plane.so", *args[2:])

    forgot_password_task.forgot_password(*args)

    assert sent == []
