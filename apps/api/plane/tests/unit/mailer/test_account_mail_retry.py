# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Mail is sent once the mail server is back, exactly once (#784, FORK.md row 323).

Every test runs with EMAIL_DELIVERY_V2_ENABLED off and on. The tasks run eagerly,
which repeats a retried task at once, against a mail server that follows a script.
"""

import json
import logging
import smtplib
import socket
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from celery.signals import task_retry
from django.core.cache import cache
from django.db import OperationalError
from django.test import override_settings
from django.utils import timezone
from redis.exceptions import ConnectionError as ValkeyConnectionError

from plane.authentication.services.invitations import renew_invitation
from plane.authentication.utils.password_reset import generate_password_token
from plane.bgtasks import email_notification_task
from plane.bgtasks.email_delivery_task import deliver_email_outbox, recover_stale_email_outbox
from plane.bgtasks.forgot_password_task import forgot_password, send_password_reset_email
from plane.bgtasks.magic_link_code_task import magic_link
from plane.bgtasks.project_add_user_email_task import project_add_user_email
from plane.bgtasks.project_invitation_task import project_invitation
from plane.bgtasks.user_activation_email_task import user_activation_email
from plane.bgtasks.user_deactivation_email_task import user_deactivation_email
from plane.bgtasks.user_email_update_task import (
    email_change_account_key,
    email_update_code_pointer,
    send_email_update_confirmation,
    send_email_update_magic_code,
)
from plane.bgtasks.workspace_invitation_task import workspace_invitation
from plane.db.models import (
    EmailNotificationLog,
    EmailOutbox,
    Issue,
    Project,
    ProjectMember,
    ProjectMemberInvite,
    User,
    WorkspaceMemberInvite,
)
from plane.mailer.enums import DeliveryMode, MailPolicyClass, OutboxStatus
from plane.mailer.exceptions import MailPolicyError, MailRetryableError
from plane.mailer.retry import LONG_RETRY_DELAYS, RETRY_DELAYS, SILENCE_SECONDS, _silence_key, _wait
from plane.mailer.service import CLEAR_INTERRUPTED, CLEAR_RETRY_WINDOW, enqueue_rendered_email
from plane.settings.redis import redis_instance
from plane.tests.factories import ProjectFactory, ProjectMemberFactory, UserFactory, WorkspaceFactory

pytestmark = [pytest.mark.unit, pytest.mark.django_db]

SITE = "https://hangar.test"
SENDER = "Hangar <hello@hangar.test>"
TO = "retry-me@example.com"
CODE = "48151623"
TOKEN = "invitation-token-4815"
MAIL_CONFIGURATION = ("mail.example.com", "", "", 587, "0", "0", SENDER)
# What must never be in a log line.
SECRETS = (TO, CODE, TOKEN, "uidb64")


class MailServer:
    """Follows ``script``, one step for each attempt, and accepts mail once it is over.

    unresolved, refused: not reachable. silent: takes the connection, but does not
    answer before the time-out. forbidden: its name has a private address.
    greylisted: refuses the recipient for now. busy, rejected: refuses the message
    for now, for good. lost: accepts it, then the connection ends. hangs: takes the
    message and does not answer before the time-out. A callable runs
    first and may name the step; otherwise the server is unreachable.
    """

    def __init__(self, *script):
        self.script = list(script)
        self.attempts = 0
        self.accepted = []

    def getaddrinfo(self, host, port):
        self.attempts += 1
        self.step = self.script.pop(0) if self.script else "up"
        if callable(self.step):
            step = self.step()
            self.step = step if step in ("up", "rejected", "lost", "silent") else "refused"
        if self.step == "unresolved":
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
        address = "10.0.0.5" if self.step == "forbidden" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    def connect(self, host, port, *, addresses, timeout):
        assert addresses == ["93.184.216.34"], "connected to an address that was not validated"
        if self.step == "refused":
            raise ConnectionRefusedError("Connection refused")
        if self.step == "silent":
            try:
                raise TimeoutError("timed out")
            except OSError as exc:  # as smtplib does while it waits for the greeting
                raise smtplib.SMTPServerDisconnected(f"Connection unexpectedly closed: {exc}")
        return self

    def send_message(self, message):
        if self.step == "busy":
            raise smtplib.SMTPDataError(451, f"<{TO}> try again later".encode())
        if self.step == "greylisted":
            raise smtplib.SMTPRecipientsRefused({TO: (450, f"<{TO}> greylisted".encode())})
        if self.step == "rejected":
            raise smtplib.SMTPDataError(554, f"<{TO}> rejected".encode())
        self.accepted.append(message)
        if self.step == "lost":
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        if self.step == "hangs":
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed") from TimeoutError("timed out")
        return {}

    def ehlo(self):
        pass

    quit = ehlo


@pytest.fixture(params=[False, True], ids=["v2-off", "v2-on"])
def outbox(request):
    with override_settings(
        EMAIL_DELIVERY_V2_ENABLED=request.param,
        EMAIL_OPENPGP_ENABLED=False,
        EMAIL_PROVIDER="smtp",
        EMAIL_REPLY_TO="",
        SMTP_ALLOWED_HOSTS=[],
        SMTP_ALLOWED_IPS=[],
        SMTP_ALLOWED_PORTS={587},
        WEB_URL=SITE,
        APP_BASE_URL=SITE,
    ):
        yield request.param


@pytest.fixture
def mail_server():
    server = MailServer()
    with (
        patch(
            "plane.utils.ip_address.socket",
            SimpleNamespace(getaddrinfo=server.getaddrinfo, gaierror=socket.gaierror),
        ),
        patch("plane.mailer.transports.smtp._PinnedSMTP", server.connect),
        patch("plane.mailer.transports.smtp.get_email_configuration", return_value=MAIL_CONFIGURATION),
        patch("plane.mailer.service.get_email_configuration", return_value=MAIL_CONFIGURATION),
        patch("plane.mailer.retry.get_email_configuration", return_value=MAIL_CONFIGURATION),
    ):
        yield server
        cache.delete(_silence_key())


@pytest.fixture
def delays():
    seen = []

    def record(reason=None, **kwargs):
        seen.append(reason.when)
        # The wait passes at once; let what is kept in Valkey grow older by it.
        key = _silence_key()
        if remaining := cache.ttl(key):
            if remaining > reason.when:
                cache.expire(key, timeout=remaining - reason.when)
            else:
                cache.delete(key)

    task_retry.connect(record)
    yield seen
    task_retry.disconnect(record)


@pytest.fixture(autouse=True)
def clean_codes():
    yield
    redis_instance().delete(f"magic_{TO}")
    cache.clear()


def _user(email=TO):
    return User.objects.filter(email=email).first() or UserFactory(email=email, username=uuid4().hex)


def _issue_code(token=CODE):
    redis_instance().set(f"magic_{TO}", json.dumps({"email": TO, "token": token}), ex=600)


def _issue_update_code(user_id="someone", token=CODE):
    key = f"magic_email_update_{user_id}_{TO}"
    cache.set(key, json.dumps({"token": token}), timeout=600)
    cache.set(email_update_code_pointer(TO, token), key, timeout=600)
    return key


def _sign_in_code():
    _issue_code()
    return magic_link, (TO, f"magic_{TO}", CODE)


def _password_reset():
    _user()
    return send_password_reset_email, (TO, "app")


def _legacy_password_reset():
    return forgot_password, ("Ada", TO, *generate_password_token(_user()), SITE)


def _workspace_invitation():
    inviter = UserFactory()
    workspace = WorkspaceFactory(owner=inviter)
    WorkspaceMemberInvite.objects.create(
        workspace=workspace, email=TO, token=TOKEN, expires_at=timezone.now() + timedelta(days=7)
    )
    return workspace_invitation, (TO, workspace.id, TOKEN, SITE, inviter.email)


def _project_invitation():
    inviter = UserFactory()
    project = ProjectFactory(workspace=WorkspaceFactory(owner=inviter))
    ProjectMemberInvite.objects.create(project=project, email=TO, token=TOKEN)
    return project_invitation, (TO, project.id, TOKEN, SITE, inviter.email)


def _added_to_project():
    inviter = UserFactory()
    project = ProjectFactory(workspace=WorkspaceFactory(owner=inviter))
    member = ProjectMemberFactory(project=project, member=_user())
    return project_add_user_email, (SITE, member.id, inviter.id)


def _activation():
    return user_activation_email, (SITE, _user().id)


def _deactivation():
    user = _user()
    User.objects.filter(pk=user.pk).update(is_active=False)
    return user_deactivation_email, (SITE, user.id)


def _email_update_code():
    _issue_update_code()
    return send_email_update_magic_code, (TO, CODE)


def _email_updated():
    return send_email_update_confirmation, (TO, uuid4().hex)


MAILS = [
    pytest.param(mail, id=mail.__name__.strip("_"))
    for mail in (
        _sign_in_code,
        _password_reset,
        _legacy_password_reset,
        _workspace_invitation,
        _project_invitation,
        _added_to_project,
        _activation,
        _deactivation,
        _email_update_code,
        _email_updated,
    )
]
# No code in it, and still worth having hours later.
LASTING = (_workspace_invitation, _project_invitation, _added_to_project, _deactivation, _email_updated)


def _schedule(mail):
    return list(LONG_RETRY_DELAYS if mail in LASTING else RETRY_DELAYS)


def _follow(delays, schedule):
    """Long waits are up to a fifth shorter, so that waiting mails do not all come due together."""
    return len(delays) == len(schedule) and all(
        0.8 * planned <= wait <= planned if planned >= 600 else wait == planned
        for wait, planned in zip(delays, schedule)
    )


def _run(mail, caplog):
    task, args = mail()
    with caplog.at_level(logging.INFO):
        task.apply(args=args)
    for secret in SECRETS:
        assert secret not in caplog.text
    # The task ends normally, so Celery does not report a failure of its own as well.
    assert not [r for r in caplog.records if r.name.startswith("celery") and r.levelno >= logging.WARNING]
    return task


def _lost_lines(caplog):
    return [
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("plane.") and r.levelno >= logging.WARNING and "not " in r.getMessage()
    ]


@pytest.mark.parametrize("mail", MAILS)
@pytest.mark.parametrize("outage", [("refused",), ("unresolved",), ("unresolved", "refused", "greylisted", "busy")])
def test_account_mail_arrives_once_after_an_outage(outbox, mail_server, delays, caplog, mail, outage):
    mail_server.script = list(outage)

    _run(mail, caplog)

    assert [m["To"] for m in mail_server.accepted] == [TO]
    assert _follow(delays, _schedule(mail)[: len(outage)])
    assert _lost_lines(caplog) == []
    if outbox:
        row = EmailOutbox.objects.get()
        assert (row.status, row.attempts) == (OutboxStatus.ACCEPTED, len(outage) + 1)
        assert row.message_id == mail_server.accepted[0]["Message-ID"]
        assert row.receipt_code in str(mail_server.accepted[0])
        assert (row.last_error_code, row.lease_expires_at, bytes(row.encrypted_message)) == ("", None, b"")
    else:
        assert not EmailOutbox.objects.exists()


@pytest.mark.parametrize("mail", MAILS)
def test_a_forbidden_address_is_not_tried_again(outbox, mail_server, delays, caplog, mail):
    mail_server.script = ["forbidden"]

    _run(mail, caplog)

    assert (mail_server.attempts, mail_server.accepted, delays) == (1, [], [])
    (line,) = _lost_lines(caplog)
    assert "MailConfigurationError: SMTP destination is not allowed by deployment policy" in line


@pytest.mark.parametrize("mail", MAILS)
def test_mail_the_server_rejects_for_good_is_not_tried_again(outbox, mail_server, delays, caplog, mail):
    mail_server.script = ["rejected"]

    _run(mail, caplog)

    assert (mail_server.attempts, mail_server.accepted, delays) == (1, [], [])
    (line,) = _lost_lines(caplog)
    assert "MailPermanentError: SMTP permanent data failure (554)" in line


def test_the_address_is_validated_again_on_every_attempt(outbox, mail_server, delays, caplog):
    mail_server.script = ["unresolved", "forbidden"]

    _run(_sign_in_code, caplog)

    assert (mail_server.attempts, mail_server.accepted) == (2, [])
    assert len(_lost_lines(caplog)) == 1


@pytest.mark.parametrize("step", ["lost", "hangs"])
@pytest.mark.parametrize("mail", MAILS)
def test_mail_the_server_may_have_accepted_is_not_sent_twice(outbox, mail_server, delays, caplog, mail, step):
    mail_server.script = ["refused", step]

    _run(mail, caplog)

    assert len(mail_server.accepted) == 1
    assert mail_server.attempts == 2
    assert len(_lost_lines(caplog)) == 1
    if outbox:
        assert EmailOutbox.objects.get().status == OutboxStatus.ACCEPTANCE_UNKNOWN


@pytest.mark.parametrize("mail", MAILS)
def test_the_attempts_are_bounded_and_the_last_failure_is_logged(outbox, mail_server, delays, caplog, mail):
    mail_server.script = ["busy"] * 30

    task = _run(mail, caplog)

    attempts = 19 if mail in LASTING else 6
    assert mail_server.attempts == attempts
    assert _follow(delays, _schedule(mail))
    assert mail_server.accepted == []
    (line,) = _lost_lines(caplog)
    assert line.startswith(f"Account email not sent: {task.name}, attempt {attempts}, MailRetryableError: SMTP temp")


def test_the_waits_fit_the_life_of_a_code_and_the_broker():
    assert list(RETRY_DELAYS) == sorted(RETRY_DELAYS)
    assert sum(RETRY_DELAYS) < 600
    assert len(RETRY_DELAYS) <= magic_link.max_retries

    assert LONG_RETRY_DELAYS[: len(RETRY_DELAYS)] == RETRY_DELAYS
    assert list(LONG_RETRY_DELAYS) == sorted(LONG_RETRY_DELAYS)
    # RabbitMQ takes a message back that a worker holds for 30 minutes.
    assert max(LONG_RETRY_DELAYS) <= 15 * 60
    assert timedelta(hours=2) <= timedelta(seconds=0.8 * sum(LONG_RETRY_DELAYS))
    assert timedelta(seconds=sum(LONG_RETRY_DELAYS)) <= timedelta(hours=4) < CLEAR_RETRY_WINDOW
    for task in (
        workspace_invitation,
        project_invitation,
        project_add_user_email,
        user_deactivation_email,
        send_email_update_confirmation,
    ):
        assert task.max_retries == len(LONG_RETRY_DELAYS)


@pytest.mark.parametrize("mail", LASTING)
def test_lasting_mail_arrives_once_when_the_server_returns_after_an_hour(outbox, mail_server, delays, caplog, mail):
    def the_server_is_down():
        recover_stale_email_outbox()  # runs all the time
        if sum(delays) < 3600:
            mail_server.script.append(the_server_is_down)

    mail_server.script = [the_server_is_down]

    _run(mail, caplog)

    assert 3600 <= sum(delays) <= 3600 + 2 * 900
    assert [m["To"] for m in mail_server.accepted] == [TO]
    assert _lost_lines(caplog) == []


@pytest.mark.parametrize("mail", MAILS)
def test_a_silent_server_is_not_asked_again_by_every_attempt(outbox, mail_server, delays, caplog, mail):
    """Each attempt would hold a worker process until the time-out."""
    mail_server.script = ["silent"] * 30

    task = _run(mail, caplog)

    schedule = _schedule(mail)
    assert _follow(delays, schedule)
    assert mail_server.accepted == []
    if mail in LASTING:
        assert mail_server.attempts == 16  # alone; several waiting mails share what one of them found out
    else:
        assert mail_server.attempts == 4  # the first two, the one after 220 seconds and the last
    (line,) = _lost_lines(caplog)
    assert f"{task.name}, attempt {len(schedule) + 1}, " in line
    if outbox:
        row = EmailOutbox.objects.get()
        assert (row.status, row.attempts) == (OutboxStatus.FAILED_RETRYABLE, mail_server.attempts)


@pytest.mark.parametrize("mail", MAILS)
def test_mail_arrives_once_after_a_silence(outbox, mail_server, delays, caplog, mail):
    mail_server.script = ["refused", "silent"]

    _run(mail, caplog)

    assert [m["To"] for m in mail_server.accepted] == [TO]
    assert mail_server.attempts == 3
    assert _lost_lines(caplog) == []
    if outbox:
        row = EmailOutbox.objects.get()
        assert (row.status, row.attempts) == (OutboxStatus.ACCEPTED, 3)
        assert row.message_id == mail_server.accepted[0]["Message-ID"]


def _note_silence():
    cache.set(_silence_key(), 1, timeout=SILENCE_SECONDS)


@pytest.mark.parametrize("mail", MAILS)
def test_the_first_attempt_waits_only_when_nobody_waits_for_the_mail(outbox, mail_server, delays, caplog, mail):
    """Hundreds of new invitations must not each wait for a silent server; a sign-in code goes out at once."""
    _note_silence()

    _run(mail, caplog)

    assert len(mail_server.accepted) == mail_server.attempts == 1
    assert (delays != []) is (mail in LASTING)
    assert sum(delays) <= 220


@pytest.mark.parametrize("retries", [0, 1, len(RETRY_DELAYS)])
@pytest.mark.parametrize("mail", [m for m in MAILS if m.values[0] not in LASTING])
def test_the_first_two_attempts_and_the_last_one_for_a_code_are_made_in_any_case(
    outbox, mail_server, delays, mail, retries
):
    task, args = mail()
    _note_silence()

    task.apply(args=args, retries=retries)

    assert delays == []

    assert len(mail_server.accepted) == 1


@pytest.mark.parametrize("mail", LASTING)
def test_the_last_attempt_of_waiting_mail_does_not_block_the_worker(outbox, mail_server, caplog, mail):
    """After hours of silence the last attempts of all waiting mails would come together."""
    task, args = mail()
    _note_silence()

    task.apply(args=args, retries=len(LONG_RETRY_DELAYS))

    assert mail_server.attempts == 0
    assert _lost_lines(caplog) == [
        f"Account email not sent: {task.name}, attempt 19, MailRetryableError: "
        "The mail server did not answer another attempt a moment ago"
    ]


@pytest.mark.parametrize("position,value", [(0, "new.example.com"), (3, 465), (4, "1"), (5, "1")])
def test_another_mail_server_is_not_held_back(outbox, mail_server, delays, position, value):
    _note_silence()
    task, args = _workspace_invitation()
    changed = list(MAIL_CONFIGURATION)
    assert str(changed[position]) != str(value)
    changed[position] = value

    with patch("plane.mailer.retry.get_email_configuration", return_value=changed):
        task.apply(args=args)

    assert (len(mail_server.accepted), delays) == (1, [])


@pytest.mark.parametrize("step", ["refused", "unresolved", "busy", "greylisted"])
def test_an_answer_is_not_taken_for_silence(outbox, mail_server, delays, step):
    mail_server.script = [step]
    task, args = _workspace_invitation()

    task.apply(args=args)

    assert (mail_server.attempts, delays) == (2, [RETRY_DELAYS[0]])


def test_a_sent_mail_ends_the_silence(outbox, mail_server, delays):
    """The server answers again, so the mails that wait need not wait for the rest of the three minutes."""
    invitation, invitation_args = _project_invitation()
    _note_silence()

    # An invitation would not connect now; a mail that somebody waits for does.
    task, args = _sign_in_code()
    task.apply(args=args)
    assert cache.get(_silence_key()) is None

    invitation.apply(args=invitation_args)
    assert (len(mail_server.accepted), delays) == (2, [])


@pytest.mark.parametrize("step", ["refused", "busy", "rejected", "lost", "forbidden"])
def test_only_a_sent_mail_ends_the_silence(outbox, mail_server, step):
    mail_server.script = [step]
    _note_silence()
    task, args = _sign_in_code()

    task(*args)  # as a function, so without a next attempt

    assert mail_server.attempts == 1
    assert cache.get(_silence_key()) == 1


@pytest.mark.parametrize("mail", MAILS)
@pytest.mark.parametrize("error", [ValkeyConnectionError("refused"), OperationalError("gone"), ValueError("other")])
def test_a_sent_mail_stays_sent_when_the_silence_cannot_be_cleared(outbox, mail_server, delays, caplog, mail, error):
    """The mail is out: an error here must not send it again."""
    with patch("plane.mailer.retry.cache") as store:
        store.get.return_value = None
        store.delete.side_effect = error
        _run(mail, caplog)

    assert store.delete.called
    assert (len(mail_server.accepted), mail_server.attempts, delays) == (1, 1, [])
    assert _lost_lines(caplog) == []
    if outbox:
        assert EmailOutbox.objects.get().status == OutboxStatus.ACCEPTED


def test_a_notification_that_was_sent_ends_the_silence(outbox, mail_server, notification):
    _note_silence()

    _five_minutes_pass()

    assert len(mail_server.accepted) == 1
    assert cache.get(_silence_key()) is None


def test_a_task_called_as_a_function_sends_at_once(outbox, mail_server):
    """It has no next attempt to wait for."""
    task, args = _workspace_invitation()
    _note_silence()

    task(*args)

    assert len(mail_server.accepted) == 1


def test_long_waits_are_shortened_at_random_and_short_ones_are_not():
    waits = {_wait(900) for _ in range(300)}

    assert 720 <= min(waits) < 760
    assert 860 < max(waits) <= 900
    assert {_wait(wait) for wait in RETRY_DELAYS} == set(RETRY_DELAYS)


def test_mail_is_tried_when_valkey_is_not_there(outbox, mail_server, delays):
    mail_server.script = ["silent"]
    task, args = _workspace_invitation()

    with patch("plane.mailer.retry.cache") as store:
        store.get.side_effect = store.set.side_effect = ValkeyConnectionError("refused")
        task.apply(args=args)

    assert (mail_server.attempts, len(mail_server.accepted)) == (2, 1)


@pytest.mark.parametrize("mail", LASTING)
def test_a_database_error_late_in_the_schedule_does_not_lose_the_mail(outbox, mail_server, mail):
    task, args = mail()
    calls = []

    def enqueue(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OperationalError("server closed the connection")
        return enqueue_rendered_email(**kwargs)

    with patch(f"{task.run.__module__}.enqueue_rendered_email", side_effect=enqueue):
        task.apply(args=args, retries=len(RETRY_DELAYS) + 3)

    assert len(mail_server.accepted) == 1


def _answer_invitation(model):
    return lambda: model.objects.update(responded_at=timezone.now())


def _update_invitation(**fields):
    return lambda: WorkspaceMemberInvite.objects.update(**fields)


@pytest.mark.parametrize(
    "mail,change",
    [
        pytest.param(_sign_in_code, lambda: redis_instance().delete(f"magic_{TO}"), id="code-used-or-expired"),
        pytest.param(_sign_in_code, lambda: _issue_code("99999999"), id="newer-code"),
        pytest.param(
            _email_update_code, lambda: cache.delete(f"magic_email_update_someone_{TO}"), id="update-code-used"
        ),
        pytest.param(_email_update_code, lambda: _issue_update_code(token="99999999"), id="newer-update-code"),
        pytest.param(_email_update_code, cache.clear, id="update-code-expired"),
        pytest.param(_password_reset, lambda: _change_password(), id="password-changed"),
        pytest.param(_legacy_password_reset, lambda: _change_password(), id="legacy-link-used"),
        pytest.param(_workspace_invitation, _answer_invitation(WorkspaceMemberInvite), id="invitation-answered"),
        pytest.param(_workspace_invitation, _update_invitation(accepted=True), id="invitation-accepted"),
        pytest.param(_workspace_invitation, _update_invitation(revoked_at=timezone.now()), id="invitation-withdrawn"),
        pytest.param(_workspace_invitation, _update_invitation(consumed_at=timezone.now()), id="invitation-consumed"),
        pytest.param(
            _workspace_invitation,
            lambda: WorkspaceMemberInvite.objects.update(expires_at=timezone.now()),
            id="invitation-expired",
        ),
        pytest.param(_project_invitation, _answer_invitation(ProjectMemberInvite), id="project-invitation-answered"),
        pytest.param(
            _project_invitation,
            lambda: ProjectMemberInvite.objects.update(created_at=timezone.now() - timedelta(days=8)),
            id="project-invitation-expired",
        ),
        pytest.param(
            _added_to_project, lambda: ProjectMember.objects.update(is_active=False), id="removed-from-the-project"
        ),
        pytest.param(
            _added_to_project, lambda: Project.objects.update(deleted_at=timezone.now()), id="project-deleted"
        ),
        pytest.param(_deactivation, lambda: User.objects.update(is_active=True), id="active-again"),
    ],
)
def test_mail_that_is_no_longer_true_is_not_sent(outbox, mail_server, delays, caplog, mail, change):
    mail_server.script = [change]

    task = _run(mail, caplog)

    assert (mail_server.attempts, mail_server.accepted) == (1, [])
    assert _lost_lines(caplog) == [f"Account email not sent: {task.name}, attempt 2, it is no longer valid"]


def _change_password():
    user = User.objects.get(email=TO)
    user.set_password("another-long-password-42")
    user.save()


@pytest.mark.parametrize(
    "mail,change",
    [
        pytest.param(_workspace_invitation, _update_invitation(token="renewed"), id="renewed"),
        pytest.param(_workspace_invitation, _update_invitation(deleted_at=timezone.now()), id="deleted"),
        pytest.param(
            _project_invitation,
            lambda: ProjectMemberInvite.objects.update(deleted_at=timezone.now()),
            id="project-invitation-withdrawn",
        ),
    ],
)
def test_the_link_of_an_invitation_that_is_gone_is_not_sent(outbox, mail_server, delays, caplog, mail, change):
    mail_server.script = [change]

    _run(mail, caplog)

    assert (mail_server.attempts, mail_server.accepted) == (1, [])


def test_an_invitation_sent_again_while_the_first_one_waits_arrives_once(outbox, mail_server, delays):
    """Sending again makes a new link, so the mail that waits is no longer sent."""
    task, args = _workspace_invitation()

    def the_admin_sends_it_again():
        invitation = WorkspaceMemberInvite.objects.get()
        renew_invitation(invitation, timezone.now() + timedelta(minutes=30))
        mail_server.script = ["up"]
        task.apply(args=(TO, args[1], invitation.token, *args[3:]))
        mail_server.script = []

    mail_server.script = ["refused"] * 7 + [the_admin_sends_it_again]
    task.apply(args=args)

    (message,) = mail_server.accepted
    assert WorkspaceMemberInvite.objects.get().token in message.get_body(("plain",)).get_content()
    assert TOKEN not in str(message)


def _text(message):
    return " ".join(message.get_body(("plain",)).get_content().split())


def _sign_up_with_the_old_address():
    UserFactory(email=TO, username=uuid4().hex)


@pytest.mark.parametrize(
    "account,change,says",
    [
        pytest.param(TO, lambda: None, "log in", id="the-new-address"),
        pytest.param("new@example.com", lambda: None, "gone", id="the-old-address"),
        pytest.param("new@example.com", _sign_up_with_the_old_address, "gone", id="another-account-has-the-old-one"),
        pytest.param(TO, lambda: User.objects.update(email="third@example.com"), "gone", id="changed-again-meanwhile"),
        pytest.param("new@example.com", lambda: User.objects.update(email=TO), "log in", id="changed-back-meanwhile"),
        pytest.param(TO, lambda: User.objects.update(is_active=False), "gone", id="deactivated-meanwhile"),
        pytest.param(TO, cache.clear, "changed", id="account-unknown"),
    ],
)
def test_the_notice_about_a_changed_address_is_true_when_it_is_sent(
    outbox, mail_server, delays, caplog, account, change, says
):
    event_id = uuid4().hex
    cache.set(email_change_account_key(event_id), str(_user(account).id), timeout=600)
    mail_server.script = [change]

    _run(lambda: (send_email_update_confirmation, (TO, event_id)), caplog)

    (message,) = mail_server.accepted
    text = _text(message)
    assert message["To"] == TO
    assert ("You can now log in to this account using this email address" in text) is (says == "log in")
    assert ("can no longer be used to log in to this account" in text) is (says == "gone")
    assert ("The email address of your Hangar account was changed" in text) is (says != "log in")
    assert ("sent to its old and its new address" in text) is (says == "changed")


def test_the_notice_goes_out_when_valkey_is_not_there(outbox, mail_server):
    with patch("plane.bgtasks.user_email_update_task.cache") as store:
        store.get.side_effect = ValkeyConnectionError("refused")
        send_email_update_confirmation.apply(args=(TO, uuid4().hex))

    (message,) = mail_server.accepted
    assert "sent to its old and its new address" in _text(message)


@pytest.mark.parametrize("mail", [_workspace_invitation, _project_invitation])
def test_an_invitation_arrives_when_the_person_registers_between_two_attempts(
    outbox, mail_server, delays, caplog, mail
):
    mail_server.script = [_user]

    _run(mail, caplog)

    assert [m["To"] for m in mail_server.accepted] == [TO]
    if outbox:
        row = EmailOutbox.objects.get()
        assert (row.status, row.recipient) == (OutboxStatus.ACCEPTED, User.objects.get(email=TO))
        assert row.template_key.endswith("_known")


@pytest.mark.parametrize("first_attempt,sent", [(True, 1), (False, 0)])
def test_an_update_code_from_an_older_api_is_sent_by_the_first_attempt_only(
    outbox, mail_server, caplog, first_attempt, sent
):
    """An API from before the upgrade does not say where it keeps the code."""
    send_email_update_magic_code.apply(args=(TO, CODE), retries=0 if first_attempt else 1)

    assert len(mail_server.accepted) == sent


@pytest.mark.parametrize("mail", [_sign_in_code, _email_update_code])
def test_a_code_is_sent_once_valkey_answers_again(outbox, mail_server, delays, caplog, mail):
    module = f"plane.bgtasks.{'magic_link_code' if mail is _sign_in_code else 'user_email_update'}_task"
    task, args = mail()
    target = f"{module}.redis_instance" if mail is _sign_in_code else f"{module}.cache"
    real = redis_instance() if mail is _sign_in_code else cache
    answers = [ValkeyConnectionError("down")]

    def get(key):
        if answers:
            raise answers.pop()
        return real.get(key)

    store = SimpleNamespace(get=get)
    with patch(target, (lambda: store) if mail is _sign_in_code else store):
        task.apply(args=args)

    assert len(mail_server.accepted) == 1
    assert delays == [RETRY_DELAYS[0]]


def test_a_reset_retried_after_a_database_error_is_sent(outbox, mail_server, caplog):
    """That attempt stored nothing about the account; the next one must not take this for a used link."""
    task, args = _password_reset()
    real_filter = User.objects.filter
    errors = [OperationalError("db down")]

    def flaky(**kwargs):
        if errors:
            raise errors.pop()
        return real_filter(**kwargs)

    with patch.object(User.objects, "filter", side_effect=flaky):
        task.apply(args=args)

    assert len(mail_server.accepted) == 1


# -- Work item notifications ---------------------------------------------------


@pytest.fixture
def notification():
    actor = UserFactory()
    project = ProjectFactory(workspace=WorkspaceFactory(owner=actor))
    issue = Issue(name="Replace the boiler", project=project, workspace=project.workspace)
    issue.save(created_by_id=actor.id)
    return EmailNotificationLog.objects.create(
        receiver=_user(),
        triggered_by=actor,
        entity_identifier=issue.id,
        entity_name="issue",
        entity="issue",
        data={
            "issue_activity": {
                "field": "name",
                "old_value": "before",
                "new_value": "after",
                "activity_time": "2026-12-22T10:00:00Z",
            }
        },
    )


def _five_minutes_pass(times=1):
    """What beat does every five minutes, with the notification task run in place."""
    task = email_notification_task.send_email_notification
    with patch.object(task, "delay", side_effect=lambda **kwargs: task(**kwargs)):
        for _ in range(times):
            email_notification_task.stack_email_notification()


@pytest.mark.parametrize("outage", ["refused", "unresolved"])
def test_a_notification_arrives_once_after_an_outage(outbox, mail_server, notification, outage):
    mail_server.script = [outage]

    _five_minutes_pass()
    notification.refresh_from_db()
    assert (notification.processed_at, notification.sent_at, notification.attempts) == (None, None, 1)

    _five_minutes_pass(times=3)
    notification.refresh_from_db()
    assert notification.processed_at and notification.sent_at
    assert [m["To"] for m in mail_server.accepted] == [TO]
    assert mail_server.attempts == 2


@pytest.mark.parametrize("step", ["busy", "greylisted", "rejected", "lost"])
def test_a_failed_notification_does_not_log_what_the_server_answered(outbox, mail_server, notification, caplog, step):
    mail_server.script = [step]

    with caplog.at_level(logging.DEBUG):
        _five_minutes_pass()

    assert TO not in caplog.text
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]
    notification.refresh_from_db()
    assert TO not in notification.last_error


def test_a_notification_is_given_up_after_five_attempts_with_a_line_in_the_log(
    outbox, mail_server, notification, caplog
):
    mail_server.script = ["refused"] * 20

    _five_minutes_pass(times=8)

    notification.refresh_from_db()
    assert mail_server.attempts == notification.attempts == 5
    assert notification.processed_at and not notification.sent_at
    assert "SMTP connection failed before message submission" in caplog.text


@pytest.mark.parametrize("outbox", [True], indirect=True, ids=["v2-on"])
def test_a_notification_the_server_may_have_accepted_is_not_sent_twice(outbox, mail_server, notification):
    """With the outbox only: without it a notification keeps its own retry rules."""
    mail_server.script = ["lost"]

    _five_minutes_pass(times=3)

    assert len(mail_server.accepted) == 1


# -- The outbox row ------------------------------------------------------------


@pytest.fixture
def with_outbox():
    with override_settings(
        EMAIL_DELIVERY_V2_ENABLED=True,
        EMAIL_PROVIDER="smtp",
        EMAIL_REPLY_TO="",
        SMTP_ALLOWED_HOSTS=[],
        SMTP_ALLOWED_IPS=[],
        SMTP_ALLOWED_PORTS={587},
    ):
        yield


def _enqueue(to=TO, template_key="auth.magic_signin"):
    return enqueue_rendered_email(
        recipient_email=to,
        template_key=template_key,
        subject="Login code",
        text_body=f"Code {CODE}",
        idempotency_key="test:one-intent",
        expires_in=timedelta(minutes=10),
    )


def _recovery_finds_a_stale_row(then="refused"):
    """The attempt outlives its lease and the recovery task runs before it ends."""
    EmailOutbox.objects.update(lease_expires_at=timezone.now())
    recover_stale_email_outbox()
    assert EmailOutbox.objects.get().status == OutboxStatus.ACCEPTANCE_UNKNOWN
    return then


@pytest.mark.parametrize("outbox", [True], indirect=True, ids=["v2-on"])
@pytest.mark.parametrize("mail", [_sign_in_code, _workspace_invitation, _project_invitation])
def test_account_mail_is_tried_again_after_a_slow_attempt(outbox, mail_server, delays, caplog, mail):
    mail_server.script = [_recovery_finds_a_stale_row, _recovery_finds_a_stale_row]

    _run(mail, caplog)

    assert len(mail_server.accepted) == 1
    assert EmailOutbox.objects.get().status == OutboxStatus.ACCEPTED


@pytest.mark.parametrize("outbox", [True], indirect=True, ids=["v2-on"])
def test_a_notification_is_tried_again_after_a_slow_attempt(outbox, mail_server, notification):
    mail_server.script = [_recovery_finds_a_stale_row]

    _five_minutes_pass()
    notification.refresh_from_db()
    assert (notification.processed_at, notification.attempts) == (None, 1)

    _five_minutes_pass(times=2)
    notification.refresh_from_db()
    assert notification.processed_at and notification.sent_at
    assert len(mail_server.accepted) == 1


@pytest.mark.parametrize(
    "step,status",
    [
        ("up", OutboxStatus.ACCEPTED),
        ("rejected", OutboxStatus.FAILED_PERMANENT),
        ("lost", OutboxStatus.ACCEPTANCE_UNKNOWN),
    ],
)
def test_a_slow_attempt_records_how_it_ended(with_outbox, mail_server, step, status):
    mail_server.script = [lambda: _recovery_finds_a_stale_row(then=step)]

    assert _enqueue().status == status
    assert _enqueue().status == status
    assert mail_server.attempts == 1


@pytest.mark.parametrize("other", [{"to": "other@example.com"}, {"template_key": "account.email_updated"}])
def test_a_row_that_may_be_tried_again_takes_no_other_mail(with_outbox, mail_server, other):
    mail_server.script = ["refused"]
    with pytest.raises(MailRetryableError):
        _enqueue()

    with pytest.raises(MailPolicyError):
        _enqueue(**other)

    row = EmailOutbox.objects.get()
    assert (row.recipient_email, row.template_key, row.attempts) == (TO, "auth.magic_signin", 1)
    assert (mail_server.attempts, mail_server.accepted) == (1, [])


@pytest.mark.parametrize(
    "written",
    [
        pytest.param({"attempts": 2}, id="a-later-attempt-runs"),
        pytest.param(
            {"attempts": 2, "status": OutboxStatus.ACCEPTANCE_UNKNOWN, "last_error_code": CLEAR_INTERRUPTED},
            id="a-later-attempt-was-interrupted",
        ),
        pytest.param(
            {"status": OutboxStatus.ACCEPTANCE_UNKNOWN, "last_error_code": "acceptance_unknown"},
            id="the-outcome-is-unknown-for-another-reason",
        ),
    ],
)
def test_an_attempt_does_not_overwrite_what_others_wrote(with_outbox, mail_server, written):
    def write():
        EmailOutbox.objects.update(**written)

    mail_server.script = [write]
    with pytest.raises(MailRetryableError):
        _enqueue()

    row = EmailOutbox.objects.get()
    assert row.status == written.get("status", OutboxStatus.PROCESSING)
    assert row.last_error_code == written.get("last_error_code", "")


def test_mail_of_a_process_that_died_stays_unknown(with_outbox, mail_server):
    class Killed(BaseException):
        pass

    def die():
        raise Killed

    mail_server.script = ["refused", die]
    with pytest.raises(MailRetryableError):
        _enqueue()
    with pytest.raises(Killed):
        _enqueue()
    _recovery_finds_a_stale_row()

    assert _enqueue().status == OutboxStatus.ACCEPTANCE_UNKNOWN
    assert (mail_server.attempts, mail_server.accepted) == (2, [])


def test_a_row_waiting_for_its_producer_is_closed_after_a_day(with_outbox, mail_server):
    mail_server.script = ["refused"]
    before = timezone.now()
    with pytest.raises(MailRetryableError):
        _enqueue()

    recover_stale_email_outbox()
    row = EmailOutbox.objects.get()
    assert before + timedelta(hours=24) <= row.lease_expires_at <= timezone.now() + timedelta(hours=24)
    assert (row.status, row.terminal_at) == (OutboxStatus.FAILED_RETRYABLE, None)

    EmailOutbox.objects.update(lease_expires_at=timezone.now())
    recover_stale_email_outbox()
    row.refresh_from_db()
    assert row.status == OutboxStatus.FAILED_PERMANENT
    assert row.terminal_at is not None
    assert _enqueue().status == OutboxStatus.FAILED_PERMANENT
    assert mail_server.accepted == []


def test_only_one_of_two_concurrent_attempts_sends(with_outbox, mail_server):
    mail_server.script = ["refused"]
    with pytest.raises(MailRetryableError):
        _enqueue()
    expires_at = EmailOutbox.objects.get().expires_at

    def other_worker_was_faster():
        EmailOutbox.objects.update(status=OutboxStatus.PROCESSING)
        return SENDER

    with patch("plane.mailer.service._configured_sender", side_effect=other_worker_was_faster):
        assert _enqueue().status == OutboxStatus.PROCESSING

    assert mail_server.accepted == []
    assert EmailOutbox.objects.get().expires_at == expires_at


@pytest.mark.parametrize(
    "step,status",
    [
        ("unresolved", OutboxStatus.FAILED_RETRYABLE),
        ("forbidden", OutboxStatus.FAILED_PERMANENT),
        ("rejected", OutboxStatus.FAILED_PERMANENT),
        ("lost", OutboxStatus.ACCEPTANCE_UNKNOWN),
    ],
)
def test_encrypted_mail_waits_for_a_name_but_not_for_a_forbidden_address(
    with_outbox, mail_server, caplog, step, status
):
    row = EmailOutbox.objects.create(
        recipient_email=TO,
        policy_class=MailPolicyClass.PROJECT_NOTIFICATION,
        template_key="notification.issue_updates",
        audit_label="Notification",
        sender=SENDER,
        delivery_mode=DeliveryMode.OPENPGP,
        encrypted_message=b"encrypted",
        idempotency_key="test:encrypted",
        message_id="<encrypted@hangar.test>",
        receipt_code="AAAA-BBBB-CCCC-DDDD-EEEE",
        status=OutboxStatus.QUEUED,
        next_attempt_at=timezone.now(),
    )
    mail_server.script = [step]

    with (
        patch("plane.bgtasks.email_delivery_task.render_outbox_message", return_value={}),
        patch.object(deliver_email_outbox, "apply_async") as again,
    ):
        deliver_email_outbox(str(row.id))

        row.refresh_from_db()
        assert row.status == status
        assert again.call_count == (1 if status == OutboxStatus.FAILED_RETRYABLE else 0)

        if status == OutboxStatus.FAILED_RETRYABLE:
            EmailOutbox.objects.update(next_attempt_at=timezone.now())
            deliver_email_outbox(str(row.id))
            row.refresh_from_db()
            assert row.status == OutboxStatus.ACCEPTED
            assert len(mail_server.accepted) == 1
        else:
            assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 1
            assert TO not in caplog.text
