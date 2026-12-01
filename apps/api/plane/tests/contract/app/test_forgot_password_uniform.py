# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The forgotten-password request does the same work for every email (FORK.md row 225).

- After the per-address limit, the per-email ``reset`` budget, the instance and
  mail-delivery checks and email validation, the request enqueues
  ``send_password_reset_email`` with the normalised email and the surface's base
  URL. It never looks the account up.
- The answer -- status, body and headers -- and the enqueue call are the same
  for a known account, an unknown email, a federated account and an inactive
  account, in the app and on published boards.
- When the broker refuses the task, every email gets that same answer, and the
  log names neither the email nor the account.
- The task decides who gets a mail; a link it sends still resets the password.
"""

import logging
import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from kombu.exceptions import OperationalError as BrokerError
from rest_framework.test import APIClient

from plane.authentication.utils.host import base_host
from plane.bgtasks import forgot_password_task
from plane.db.models import FederatedIdentity, Profile, User
from plane.tests.contract.app import test_google_auth as _google_auth
from plane.tests.contract.app.test_account_signin_throttle import _clear_budgets, _fresh_address
from plane.tests.support.reset_mail import reset_link_params, reset_mail

setup_instance = _google_auth.setup_instance

PASSWORD = "correct-horse-battery-staple-42"
NEW_PASSWORD = "another-horse-battery-staple-43"
SURFACES = {
    "/auth/forgot-password/": ("/auth/reset-password/{uidb64}/{token}/", {"is_app": True}),
    "/auth/spaces/forgot-password/": ("/auth/spaces/reset-password/{uidb64}/{token}/", {"is_space": True}),
}
FORGOT_URLS = list(SURFACES)
UNKNOWN = "forgot-nobody@plane.so"
KINDS = ("known", "unknown", "federated", "inactive")


@pytest.fixture(autouse=True)
def clean_throttles():
    cache.clear()
    _clear_budgets()
    yield
    cache.clear()
    _clear_budgets()


def _user(email, **fields):
    user = User.objects.create(email=email, username=uuid.uuid4().hex, is_password_autoset=False, **fields)
    user.set_password(PASSWORD)
    user.save()
    Profile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def emails(setup_instance):
    """One email per kind of account, each with what the request receives for it."""
    _user("forgot-known@plane.so")
    federated = _user("forgot-federated@plane.so")
    FederatedIdentity.objects.create(
        user=federated,
        provider="google",
        issuer="https://accounts.google.com",
        subject=uuid.uuid4().hex,
        subject_format="",
        email_at_link=federated.email,
        last_email=federated.email,
    )
    _user("forgot-inactive@plane.so", is_active=False)
    return {
        "known": "forgot-known@plane.so",
        "unknown": UNKNOWN,
        "federated": "forgot-federated@plane.so",
        "inactive": "forgot-inactive@plane.so",
    }


def _forgot(url, email):
    return APIClient().post(url, {"email": email}, format="json", HTTP_X_FORWARDED_FOR=_fresh_address())


def _answer(response):
    return response.status_code, response.content, sorted(response.headers.items())


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_every_kind_of_email_gets_the_same_answer_and_the_same_enqueue(emails, url):
    site = base_host(request=None, **SURFACES[url][1])

    with reset_mail(run_task=False) as mail:
        answers = {kind: _answer(_forgot(url, emails[kind])) for kind in KINDS}

    assert answers["known"][0] == 200
    assert answers["known"][1] == b'{"message":"Check your email to reset your password"}'
    for kind in KINDS:
        assert answers[kind] == answers["known"], kind
    # One call per request, the same shape for every email: the email and the site.
    assert mail.enqueued == [((emails[kind], site), {}) for kind in KINDS]


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_the_submitted_email_is_enqueued_normalised(emails, url):
    with reset_mail(run_task=False) as mail:
        _forgot(url, "  Forgot-Known@PLANE.so\t")

    ((args, _kwargs),) = mail.enqueued
    assert args[0] == "forgot-known@plane.so"


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
@pytest.mark.parametrize("kind", KINDS)
def test_the_request_never_reads_the_account(emails, url, kind):
    """No query touches the users or the identity tables: the lookup is the task's."""
    tables = (User._meta.db_table, FederatedIdentity._meta.db_table)

    with reset_mail(run_task=False), CaptureQueriesContext(connection) as queries:
        response = _forgot(url, emails[kind])

    assert response.status_code == 200
    touched = [q["sql"] for q in queries.captured_queries if any(f'"{table}"' in q["sql"] for table in tables)]
    assert touched == []


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_the_lookup_is_not_called_in_the_request(emails, url):
    with reset_mail(run_task=False), patch.object(User.objects, "filter") as lookup:
        response = _forgot(url, emails["known"])

    assert response.status_code == 200
    lookup.assert_not_called()


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_with_the_broker_down_every_email_gets_the_same_answer(emails, url, caplog):
    with (
        reset_mail(run_task=False),
        patch.object(
            forgot_password_task.send_password_reset_email, "delay", side_effect=BrokerError("connection refused")
        ) as delay,
        caplog.at_level(logging.DEBUG),
    ):
        answers = {kind: _answer(_forgot(url, emails[kind])) for kind in KINDS}

    assert delay.call_count == len(KINDS)
    assert answers["known"][0] == 200
    for kind in KINDS:
        assert answers[kind] == answers["known"], kind
    failures = [r for r in caplog.records if "could not be queued" in r.getMessage()]
    assert len(failures) == len(KINDS)
    logged = caplog.text + "".join(str(r.args) for r in caplog.records)
    for email in emails.values():
        assert email not in logged
        assert email.split("@")[0] not in logged


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_mail_goes_only_to_the_known_account(emails, url):
    with reset_mail() as mail:
        for kind in KINDS:
            _forgot(url, emails[kind])

    assert len(mail.enqueued) == len(KINDS)
    assert mail.recipients == [emails["known"]]


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_the_mailed_link_resets_the_password(emails, url):
    reset_url, host = SURFACES[url]
    with reset_mail() as mail:
        _forgot(url, emails["known"])

    (sent,) = mail.sent
    assert sent["template_key"] == "auth.forgot_password"
    uidb64, token = reset_link_params(sent)
    assert sent["html_body"].count(base_host(request=None, **host)) >= 1

    response = Client().post(
        reset_url.format(uidb64=uidb64, token=token), {"password": NEW_PASSWORD}, HTTP_X_FORWARDED_FOR=_fresh_address()
    )

    assert response.status_code == 302
    assert "error_code" not in parse_qs(urlsplit(response["Location"]).query)
    user = User.objects.get(email=emails["known"])
    assert user.check_password(NEW_PASSWORD)


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_the_gates_still_run_before_the_enqueue(emails, url):
    """Invalid emails and a disabled mail service are refused alike, and nothing is enqueued."""
    with reset_mail(run_task=False) as mail:
        invalid = _forgot(url, "not-an-email")
        with (
            patch(
                "plane.authentication.views.app.password_management.is_email_delivery_configured", return_value=False
            ),
            patch(
                "plane.authentication.views.space.password_management.is_email_delivery_configured", return_value=False
            ),
        ):
            no_smtp = [_answer(_forgot(url, emails[kind])) for kind in KINDS]

    assert invalid.status_code == 400
    assert invalid.json()["error_message"] == "INVALID_EMAIL"
    assert {answer[0] for answer in no_smtp} == {400}
    assert all(answer == no_smtp[0] for answer in no_smtp)
    assert mail.enqueued == []
