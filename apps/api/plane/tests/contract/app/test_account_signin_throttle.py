# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sign-in attempts are limited per submitted account as well as per address.

The per-address limit keys on DRF's client address, which comes from
X-Forwarded-For unless NUM_PROXIES is set. Every route that checks a password
or a magic code, or issues a code, therefore also spends a budget keyed on the
submitted email (FORK.md). These tests pin that budget on each route, for an
account that exists and one that does not, and that its refusal cannot be told
apart from the per-address one.
"""

import uuid
from contextlib import contextmanager
from itertools import count
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from plane.authentication.account_throttle import (
    AccountSignInThrottle,
    account_ident,
    normalise_identifier,
)
from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES, AuthenticationException
from plane.authentication.rate_limit import AuthenticationThrottle
from plane.db.models import User
from plane.license.models import InstanceAdmin
from plane.tests.contract.app import test_google_auth as _google_auth

setup_instance = _google_auth.setup_instance

KNOWN = "known-account@plane.so"
UNKNOWN = "nobody-here@plane.so"
PASSWORD = "correct-horse-battery-staple-42"
RATE_LIMITED = "5900"

# (route, extra form fields) for the redirect (form) routes.
FORM_ROUTES = [
    (reverse("sign-in"), {"password": "wrong-password"}),
    (reverse("sign-up"), {"password": "wrong-password"}),
    (reverse("space-sign-in"), {"password": "wrong-password"}),
    (reverse("space-sign-up"), {"password": "wrong-password"}),
    (reverse("magic-sign-in"), {"code": "000000"}),
    (reverse("magic-sign-up"), {"code": "000000"}),
    (reverse("space-magic-sign-in"), {"code": "000000"}),
    (reverse("space-magic-sign-up"), {"code": "000000"}),
    ("/api/instances/admins/sign-in/", {"password": "wrong-password"}),
    ("/api/instances/admins/sign-up/", {"password": "wrong-password"}),
]
JSON_ROUTES = [reverse("magic-generate"), reverse("space-magic-generate")]

_addresses = count(1)


def _fresh_address():
    """A different client-chosen address per request, as a rotating client would send."""
    index = next(_addresses)
    return f"198.51.{index // 250}.{index % 250 + 1}"


@pytest.fixture(autouse=True)
def clean_throttles():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def known_user(db):
    user = User.objects.create(email=KNOWN, username=uuid.uuid4().hex, is_password_autoset=False)
    user.set_password(PASSWORD)
    user.save()
    return user


@pytest.fixture
def no_magic_mail():
    with (
        patch("plane.authentication.views.app.magic.magic_link.delay"),
        patch("plane.authentication.views.space.magic.magic_link.delay"),
    ):
        yield


@contextmanager
def _budget(account_rate="2/hour", address_rate="1000/minute"):
    """Pin both budgets: the account one through settings, the address one on the class."""
    with (
        override_settings(ACCOUNT_SIGNIN_RATE_LIMIT=account_rate),
        patch.object(AuthenticationThrottle, "rate", address_rate),
    ):
        yield


def _form_post(url, email, extra, address=None):
    client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")
    return client.post(
        url,
        {"email": email, **extra},
        HTTP_X_FORWARDED_FOR=address or _fresh_address(),
        follow=False,
    )


def _json_post(url, email, address=None):
    return APIClient().post(url, {"email": email}, format="json", HTTP_X_FORWARDED_FOR=address or _fresh_address())


def _query(response):
    return parse_qs(urlparse(response.url).query)


def _refused(response):
    if response.status_code == 429:
        return True
    return response.status_code == 302 and _query(response).get("error_code") == [RATE_LIMITED]


def _address_refusal_form(url, extra):
    """The redirect the per-address limit answers on this route."""
    cache.clear()
    with _budget(account_rate="1000/hour", address_rate="1/minute"):
        _form_post(url, "first@plane.so", extra, address="203.0.113.7")
        refusal = _form_post(url, "second@plane.so", extra, address="203.0.113.7")
    cache.clear()
    assert _refused(refusal)
    return refusal


def _address_refusal_json(url):
    cache.clear()
    with _budget(account_rate="1000/hour", address_rate="1/minute"):
        _json_post(url, "first@plane.so", address="203.0.113.7")
        refusal = _json_post(url, "second@plane.so", address="203.0.113.7")
    cache.clear()
    assert refusal.status_code == 429
    return refusal


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("email", [KNOWN, UNKNOWN])
@pytest.mark.parametrize("url,extra", FORM_ROUTES)
def test_each_form_route_refuses_once_the_account_budget_is_spent(setup_instance, known_user, url, extra, email):
    expected = _address_refusal_form(url, extra)

    with _budget():
        allowed = [_form_post(url, email, extra) for _ in range(2)]
        refused = _form_post(url, email, extra)

    assert not any(_refused(response) for response in allowed)
    assert _refused(refused)
    # Same status, same target, same error code and message as the per-address refusal.
    assert refused.status_code == expected.status_code
    assert refused.url == expected.url


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("email", [KNOWN, UNKNOWN])
@pytest.mark.parametrize("url", JSON_ROUTES)
def test_each_code_generation_route_refuses_once_the_account_budget_is_spent(
    setup_instance, known_user, no_magic_mail, url, email
):
    expected = _address_refusal_json(url)

    with _budget():
        allowed = [_json_post(url, email) for _ in range(2)]
        refused = _json_post(url, email)

    assert [response.status_code for response in allowed if response.status_code == 429] == []
    assert refused.status_code == 429
    assert refused.json() == expected.json()
    assert refused.json()["error_message"] == "RATE_LIMIT_EXCEEDED"


@pytest.mark.contract
@pytest.mark.django_db
def test_known_and_unknown_accounts_are_refused_alike(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget():
        known = [_form_post(url, KNOWN, extra) for _ in range(3)]
        unknown = [_form_post(url, UNKNOWN, extra) for _ in range(3)]

    assert [_refused(r) for r in known] == [False, False, True]
    assert [_refused(r) for r in unknown] == [False, False, True]
    assert known[-1].url == unknown[-1].url


@pytest.mark.contract
@pytest.mark.django_db
def test_case_and_whitespace_share_one_budget(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget():
        first = _form_post(url, "  Known-Account@PLANE.so", extra)
        second = _form_post(url, KNOWN.upper(), extra)
        third = _form_post(url, f"\t{KNOWN} ", extra)

    assert not _refused(first)
    assert not _refused(second)
    assert _refused(third)


@pytest.mark.contract
@pytest.mark.django_db
def test_one_account_spending_its_budget_leaves_another_alone(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget():
        for _ in range(3):
            _form_post(url, UNKNOWN, extra)
        other = _form_post(url, KNOWN, extra)

    assert not _refused(other)


@pytest.mark.contract
@pytest.mark.django_db
def test_routes_share_one_budget_per_account(setup_instance, known_user, no_magic_mail):
    with _budget():
        _form_post(reverse("sign-in"), KNOWN, {"password": "wrong"})
        _json_post(reverse("space-magic-generate"), KNOWN)
        refused = _form_post("/api/instances/admins/sign-in/", KNOWN, {"password": "wrong"})

    assert _refused(refused)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_correct_password_does_not_reset_or_bypass_the_budget(setup_instance, known_user):
    url = reverse("sign-in")
    with _budget():
        first = _form_post(url, KNOWN, {"password": "wrong"})
        success = _form_post(url, KNOWN, {"password": PASSWORD})
        after_success = _form_post(url, KNOWN, {"password": PASSWORD})

    assert not _refused(first)
    assert success.status_code == 302 and "error_code" not in _query(success)
    assert _refused(after_success)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_refused_attempt_never_reaches_the_credential_check(setup_instance, known_user):
    url = reverse("sign-in")
    failure = AuthenticationException(
        error_code=AUTHENTICATION_ERROR_CODES["AUTHENTICATION_FAILED_SIGN_IN"],
        error_message="AUTHENTICATION_FAILED_SIGN_IN",
    )
    with _budget(), patch("plane.authentication.views.app.email.EmailProvider") as provider:
        provider.return_value.authenticate.side_effect = failure
        attempts = [_form_post(url, KNOWN, {"password": f"guess-{index}"}) for index in range(3)]

    assert [_refused(r) for r in attempts] == [False, False, True]
    # Each allowed attempt was counted before it reached the provider; the
    # refused one never did.
    assert provider.call_count == 2


@pytest.mark.contract
@pytest.mark.django_db
def test_the_cache_key_holds_no_email(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget():
        _form_post(url, f"  {KNOWN.upper()} ", extra)

    keys = [key if isinstance(key, str) else key.decode() for key in cache.keys("*account_signin*")]
    assert keys == [f"throttle_account_signin_{account_ident(KNOWN)}"]
    for key in keys:
        assert "@" not in key
        assert "known-account" not in key.lower()
        assert "plane.so" not in key.lower()


@pytest.mark.contract
@pytest.mark.django_db
def test_the_per_address_limit_still_applies(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget(account_rate="1000/hour", address_rate="1/minute"):
        first = _form_post(url, "one@plane.so", extra, address="203.0.113.9")
        second = _form_post(url, "two@plane.so", extra, address="203.0.113.9")

    assert not _refused(first)
    assert _refused(second)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_per_address_refusal_spends_nothing_of_the_account_budget(setup_instance, known_user):
    url, extra = FORM_ROUTES[0]
    with _budget(account_rate="1/hour", address_rate="1/minute"):
        _form_post(url, "other@plane.so", extra, address="203.0.113.10")
        refused_by_address = _form_post(url, KNOWN, extra, address="203.0.113.10")
        from_elsewhere = _form_post(url, KNOWN, extra, address="203.0.113.11")

    assert _refused(refused_by_address)
    assert not _refused(from_elsewhere)


@pytest.mark.contract
@pytest.mark.django_db
def test_god_mode_counts_an_account_that_is_not_an_administrator(setup_instance, known_user):
    InstanceAdmin.objects.filter(user=known_user).delete()
    with _budget():
        results = [_form_post("/api/instances/admins/sign-in/", KNOWN, {"password": PASSWORD}) for _ in range(3)]

    assert [_refused(r) for r in results] == [False, False, True]


@pytest.mark.unit
class TestIdentifier:
    def test_normalisation_trims_and_lowercases(self):
        assert normalise_identifier("  User@Example.COM\n") == "user@example.com"

    def test_a_missing_or_non_text_identifier_has_no_key(self):
        for value in (None, False, "", "   ", ["a@b.c"]):
            assert account_ident(value) is None

    def test_the_key_depends_on_the_server_secret(self):
        with override_settings(SECRET_KEY="first-secret-value-for-the-test"):
            first = account_ident("user@example.com")
        with override_settings(SECRET_KEY="second-secret-value-for-the-test"):
            second = account_ident("user@example.com")
        assert first != second
        assert len(first) == 64

    def test_the_rate_comes_from_the_setting(self):
        with override_settings(ACCOUNT_SIGNIN_RATE_LIMIT="7/hour"):
            assert AccountSignInThrottle("user@example.com").num_requests == 7
