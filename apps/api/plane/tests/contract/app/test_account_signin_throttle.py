# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sign-in attempts are limited per submitted account as well as per address.

The per-address limit keys on DRF's client address, which comes from
X-Forwarded-For unless NUM_PROXIES is set. Every anonymous route that checks a
password or a magic code therefore also spends a budget keyed on the submitted
email (FORK.md): one for passwords, one for magic codes and one for God Mode.
These tests pin each budget on each route, for an account that exists and one
that does not, that its refusal cannot be told apart from the per-address one,
and that the budgets stay apart.
"""

import threading
import time
import uuid
from contextlib import contextmanager
from io import StringIO
from itertools import count
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.conf import settings
from django.core.management import CommandError, call_command, execute_from_command_line
from django.test import Client, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from plane.authentication import account_throttle
from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES, AuthenticationException
from plane.authentication.rate_limit import AuthenticationThrottle
from plane.db.models import User
from plane.settings.redis import redis_instance
from plane.tests.contract.app import test_google_auth as _google_auth

setup_instance = _google_auth.setup_instance

KNOWN = "known-account@plane.so"
UNKNOWN = "nobody-here@plane.so"
PASSWORD = "correct-horse-battery-staple-42"
RATE_LIMITED = "5900"
ADMIN_SIGN_IN = "/api/instances/admins/sign-in/"
ADMIN_SIGN_UP = "/api/instances/admins/sign-up/"

# (route, extra form fields, budget) for the redirect (form) routes.
FORM_ROUTES = [
    (reverse("sign-in"), {"password": "wrong-password"}, "account"),
    (reverse("sign-up"), {"password": "wrong-password"}, "account"),
    (reverse("space-sign-in"), {"password": "wrong-password"}, "account"),
    (reverse("space-sign-up"), {"password": "wrong-password"}, "account"),
    (reverse("magic-sign-in"), {"code": "000000"}, "magic"),
    (reverse("magic-sign-up"), {"code": "000000"}, "magic"),
    (reverse("space-magic-sign-in"), {"code": "000000"}, "magic"),
    (reverse("space-magic-sign-up"), {"code": "000000"}, "magic"),
    (ADMIN_SIGN_IN, {"password": "wrong-password"}, "admin"),
    (ADMIN_SIGN_UP, {"password": "wrong-password"}, "admin"),
]
JSON_ROUTES = [reverse("magic-generate"), reverse("space-magic-generate")]
PASSWORD_SIGN_IN = (reverse("sign-in"), {"password": "wrong-password"})
MAGIC_SIGN_IN = (reverse("magic-sign-in"), {"code": "000000"})

_addresses = count(1)


def _fresh_address():
    """A different client-chosen address per request, as a rotating client would send."""
    index = next(_addresses)
    return f"198.51.{index // 250}.{index % 250 + 1}"


def _clear_budgets():
    ri = redis_instance()
    keys = list(ri.scan_iter(f"{account_throttle.KEY_PREFIX}:*"))
    if keys:
        ri.delete(*keys)


@pytest.fixture(autouse=True)
def clean_throttles():
    cache.clear()
    _clear_budgets()
    yield
    cache.clear()
    _clear_budgets()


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
def _budget(account="2/hour", magic="2/hour", admin="2/hour", address="1000/minute"):
    """Pin every budget: the account ones through settings, the address one on the class."""
    with (
        override_settings(
            ACCOUNT_SIGNIN_RATE_LIMIT=account,
            ACCOUNT_MAGIC_RATE_LIMIT=magic,
            ADMIN_SIGNIN_RATE_LIMIT=admin,
        ),
        patch.object(AuthenticationThrottle, "rate", address),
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
    with _budget(account="1000/hour", magic="1000/hour", admin="1000/hour", address="1/minute"):
        _form_post(url, "first@plane.so", extra, address="203.0.113.7")
        refusal = _form_post(url, "second@plane.so", extra, address="203.0.113.7")
    cache.clear()
    _clear_budgets()
    assert _refused(refusal)
    return refusal


def _address_refusal_json(url):
    with _budget(account="1000/hour", magic="1000/hour", admin="1000/hour", address="1/minute"):
        _json_post(url, "first@plane.so", address="203.0.113.7")
        refusal = _json_post(url, "second@plane.so", address="203.0.113.7")
    cache.clear()
    _clear_budgets()
    assert refusal.status_code == 429
    return refusal


def _spend(url, extra, email, times):
    return [_form_post(url, email, extra) for _ in range(times)]


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("email", [KNOWN, UNKNOWN])
@pytest.mark.parametrize("url,extra,budget", FORM_ROUTES)
def test_each_form_route_refuses_once_its_budget_is_spent(setup_instance, known_user, url, extra, budget, email):
    expected = _address_refusal_form(url, extra)

    with _budget():
        allowed = _spend(url, extra, email, 2)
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
def test_each_code_generation_route_refuses_once_the_magic_budget_is_spent(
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
    # The wait is the whole per-address window (60 seconds for 1000/minute), a
    # constant: never derived from the account's history or from timing.
    assert refused.headers.get("Retry-After") == str(AuthenticationThrottle().duration) == "60"


@pytest.mark.contract
@pytest.mark.django_db
def test_retry_after_is_the_per_address_window(setup_instance, no_magic_mail):
    url = JSON_ROUTES[0]
    with _budget(magic="1/hour", address="1000/minute"):
        _json_post(url, KNOWN)
        per_minute = _json_post(url, KNOWN)
    _clear_budgets()
    with _budget(magic="1/day", address="1000/hour"):
        _json_post(url, KNOWN)
        per_hour = _json_post(url, KNOWN)

    # Neither the account's window (an hour, a day) nor how long ago its
    # attempts were: the per-address window.
    assert per_minute.status_code == per_hour.status_code == 429
    assert per_minute.headers["Retry-After"] == "60"
    assert per_hour.headers["Retry-After"] == "3600"


@pytest.mark.contract
@pytest.mark.django_db
def test_known_and_unknown_accounts_are_refused_alike(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget():
        known = _spend(url, extra, KNOWN, 3)
        unknown = _spend(url, extra, UNKNOWN, 3)

    assert [_refused(r) for r in known] == [False, False, True]
    assert [_refused(r) for r in unknown] == [False, False, True]
    assert known[-1].url == unknown[-1].url


@pytest.mark.contract
@pytest.mark.django_db
def test_case_and_whitespace_share_one_budget(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget():
        first = _form_post(url, "  Known-Account@PLANE.so", extra)
        second = _form_post(url, KNOWN.upper(), extra)
        third = _form_post(url, f"\t{KNOWN} ", extra)

    assert not _refused(first)
    assert not _refused(second)
    assert _refused(third)


@pytest.mark.contract
@pytest.mark.django_db
def test_an_invalid_email_spends_nothing_and_meets_the_views_own_refusal(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget():
        responses = _spend(url, extra, "not-an-email", 3)

    assert not any(_refused(r) for r in responses)
    assert all(_query(r)["error_message"] == ["INVALID_EMAIL_SIGN_IN"] for r in responses)
    assert list(redis_instance().scan_iter(f"{account_throttle.KEY_PREFIX}:*")) == []


@pytest.mark.contract
@pytest.mark.django_db
def test_one_account_spending_its_budget_leaves_another_alone(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget():
        _spend(url, extra, UNKNOWN, 3)
        other = _form_post(url, KNOWN, extra)

    assert not _refused(other)


@pytest.mark.contract
@pytest.mark.django_db
def test_password_routes_share_one_budget(setup_instance, known_user):
    with _budget():
        _form_post(reverse("sign-in"), KNOWN, {"password": "wrong"})
        _form_post(reverse("space-sign-up"), KNOWN, {"password": "wrong"})
        refused = _form_post(reverse("space-sign-in"), KNOWN, {"password": "wrong"})

    assert _refused(refused)


@pytest.mark.contract
@pytest.mark.django_db
def test_magic_routes_share_one_budget(setup_instance, known_user, no_magic_mail):
    with _budget():
        _json_post(reverse("space-magic-generate"), KNOWN)
        _form_post(reverse("magic-sign-up"), KNOWN, {"code": "000000"})
        refused = _form_post(reverse("space-magic-sign-in"), KNOWN, {"code": "000000"})

    assert _refused(refused)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_spent_password_budget_leaves_magic_codes_and_god_mode_open(setup_instance, known_user, no_magic_mail):
    with _budget():
        _spend(*PASSWORD_SIGN_IN, KNOWN, 3)
        magic = _form_post(MAGIC_SIGN_IN[0], KNOWN, MAGIC_SIGN_IN[1])
        generate = _json_post(JSON_ROUTES[0], KNOWN)
        admin = _form_post(ADMIN_SIGN_IN, KNOWN, {"password": "wrong"})

    assert not _refused(magic)
    assert generate.status_code != 429
    assert not _refused(admin)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_spent_magic_budget_leaves_passwords_open(setup_instance, known_user):
    with _budget():
        _spend(*MAGIC_SIGN_IN, KNOWN, 3)
        password = _form_post(PASSWORD_SIGN_IN[0], KNOWN, PASSWORD_SIGN_IN[1])

    assert not _refused(password)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_spent_god_mode_budget_leaves_the_app_budget_with_room(setup_instance, known_user):
    with _budget(account="5/hour", admin="2/hour"):
        admin = _spend(ADMIN_SIGN_IN, {"password": "wrong"}, KNOWN, 3)
        app = _form_post(PASSWORD_SIGN_IN[0], KNOWN, PASSWORD_SIGN_IN[1])

    assert [_refused(r) for r in admin] == [False, False, True]
    assert not _refused(app)


@pytest.mark.contract
@pytest.mark.django_db
def test_god_mode_attempts_spend_the_app_budget_but_are_never_refused_by_it(setup_instance, known_user):
    with _budget(account="2/hour", admin="10/hour"):
        admin = _spend(ADMIN_SIGN_IN, {"password": "wrong"}, KNOWN, 4)
        app = _form_post(PASSWORD_SIGN_IN[0], KNOWN, PASSWORD_SIGN_IN[1])

    assert not any(_refused(r) for r in admin)
    assert _refused(app)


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
def test_the_redis_key_holds_no_email(setup_instance, known_user):
    with _budget():
        _form_post(PASSWORD_SIGN_IN[0], f"  {KNOWN.upper()} ", PASSWORD_SIGN_IN[1])

    keys = [key.decode() for key in redis_instance().scan_iter(f"{account_throttle.KEY_PREFIX}:*")]
    assert keys == [f"hangar:signin_budget:account_signin:{account_throttle.account_ident(KNOWN)}"]
    for key in keys:
        assert "@" not in key
        assert "known-account" not in key.lower()
        assert "plane.so" not in key.lower()


@pytest.mark.contract
@pytest.mark.django_db
def test_the_per_address_limit_still_applies(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget(account="1000/hour", address="1/minute"):
        first = _form_post(url, "one@plane.so", extra, address="203.0.113.9")
        second = _form_post(url, "two@plane.so", extra, address="203.0.113.9")

    assert not _refused(first)
    assert _refused(second)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_per_address_refusal_spends_nothing_of_the_account_budget(setup_instance, known_user):
    url, extra = PASSWORD_SIGN_IN
    with _budget(account="1/hour", address="1/minute"):
        _form_post(url, "other@plane.so", extra, address="203.0.113.10")
        refused_by_address = _form_post(url, KNOWN, extra, address="203.0.113.10")
        from_elsewhere = _form_post(url, KNOWN, extra, address="203.0.113.11")

    assert _refused(refused_by_address)
    assert not _refused(from_elsewhere)


@pytest.mark.contract
@pytest.mark.django_db
class TestConcurrency:
    def _hammer(self, budget, email, threads, per_thread):
        results = []
        lock = threading.Lock()
        start = threading.Barrier(threads)

        def worker():
            start.wait()
            local = [account_throttle.spend(budget, email) for _ in range(per_thread)]
            with lock:
                results.extend(local)

        pool = [threading.Thread(target=worker) for _ in range(threads)]
        for thread in pool:
            thread.start()
        for thread in pool:
            thread.join()
        return results

    def test_concurrent_attempts_are_never_lost(self):
        with _budget(account="10000/hour"):
            results = self._hammer("account", KNOWN, threads=16, per_thread=25)
        key = account_throttle.budget_key("account", account_throttle.account_ident(KNOWN))

        assert all(results)
        assert redis_instance().zcard(key) == 400

    def test_concurrent_attempts_never_overrun_the_budget(self):
        with _budget(account="50/hour"):
            results = self._hammer("account", KNOWN, threads=16, per_thread=10)

        assert results.count(True) == 50
        assert results.count(False) == 110


@pytest.mark.contract
@pytest.mark.django_db
class TestClearCommand:
    @pytest.fixture(autouse=True)
    def api_secret_key(self, monkeypatch):
        # The command insists on SECRET_KEY in its environment, as the API has it.
        monkeypatch.setenv("SECRET_KEY", settings.SECRET_KEY)

    def _spend_all(self, email):
        with _budget(account="100/hour", magic="100/hour", admin="100/hour"):
            for budget in account_throttle.BUDGETS:
                account_throttle.spend(budget, email)

    def _keys(self, email):
        ident = account_throttle.account_ident(email)
        ri = redis_instance()
        return {budget for budget in account_throttle.BUDGETS if ri.exists(account_throttle.budget_key(budget, ident))}

    def test_clears_only_the_named_scope_of_that_email(self):
        self._spend_all(KNOWN)
        self._spend_all(UNKNOWN)
        out = StringIO()

        call_command("clear_signin_budget", f" {KNOWN.upper()}", "--scope", "admin", stdout=out)

        assert self._keys(KNOWN) == set(account_throttle.BUDGETS) - {"admin"}
        assert self._keys(UNKNOWN) == set(account_throttle.BUDGETS)
        assert "Cleared 1" in out.getvalue()
        assert KNOWN not in out.getvalue()

    def test_clears_every_scope_by_default(self):
        self._spend_all(KNOWN)

        call_command("clear_signin_budget", KNOWN, stdout=StringIO())

        assert self._keys(KNOWN) == set()

    def test_god_mode_sign_in_works_again_after_clearing(self, setup_instance, known_user):
        with _budget(admin="1/hour"):
            _form_post(ADMIN_SIGN_IN, KNOWN, {"password": "wrong"})
            assert _refused(_form_post(ADMIN_SIGN_IN, KNOWN, {"password": "wrong"}))
            call_command("clear_signin_budget", KNOWN, "--scope", "admin", stdout=StringIO())
            assert not _refused(_form_post(ADMIN_SIGN_IN, KNOWN, {"password": "wrong"}))

    def test_refuses_something_that_is_not_an_email(self):
        with pytest.raises(CommandError):
            call_command("clear_signin_budget", "not-an-email", stdout=StringIO())

    def test_refuses_to_run_without_secret_key_in_the_environment(self, monkeypatch):
        self._spend_all(KNOWN)
        monkeypatch.delenv("SECRET_KEY")

        with pytest.raises(CommandError, match="SECRET_KEY is not set"):
            call_command("clear_signin_budget", KNOWN, stdout=StringIO())
        assert self._keys(KNOWN) == set(account_throttle.BUDGETS)

    def test_refuses_with_a_non_zero_exit_from_the_command_line(self, monkeypatch):
        monkeypatch.delenv("SECRET_KEY")
        with pytest.raises(SystemExit) as exited:
            execute_from_command_line(["manage.py", "clear_signin_budget", KNOWN])
        assert exited.value.code != 0

    def test_says_so_when_nothing_matched(self):
        out = StringIO()

        call_command("clear_signin_budget", UNKNOWN, stdout=out)

        assert "No budget found for this email under this SECRET_KEY" in out.getvalue()
        assert "Cleared" not in out.getvalue()


@pytest.mark.contract
class TestWindow:
    @pytest.mark.parametrize("budget", sorted(account_throttle.BUDGETS))
    @pytest.mark.parametrize("rate,window", [("5/minute", 60), ("5/hour", 3600), ("5/day", 86400)])
    def test_every_key_expires_within_its_window(self, budget, rate, window):
        setting = account_throttle.BUDGETS[budget][1]
        with override_settings(**{setting: rate}):
            assert account_throttle.spend(budget, KNOWN)
        ttl = redis_instance().ttl(account_throttle.budget_key(budget, account_throttle.account_ident(KNOWN)))

        assert 0 < ttl <= window

    @pytest.mark.parametrize("budget", sorted(account_throttle.BUDGETS))
    def test_an_attempt_older_than_the_window_no_longer_counts(self, budget):
        """The window slides: an aged-out attempt is pruned while the key lives on.

        At 2/second, attempts at t and t+0.6 fill the window, and the second
        keeps the key alive past t+1. At t+1.2 only the first has aged out, so
        the attempt is allowed only because it was pruned.
        """
        setting = account_throttle.BUDGETS[budget][1]
        key = account_throttle.budget_key(budget, account_throttle.account_ident(KNOWN))
        ri = redis_instance()
        with override_settings(**{setting: "2/second"}):
            assert account_throttle.spend(budget, KNOWN)
            time.sleep(0.6)
            assert account_throttle.spend(budget, KNOWN)
            assert not account_throttle.spend(budget, KNOWN)
            time.sleep(0.6)
            assert ri.exists(key), "the later attempt must keep the key alive"
            assert account_throttle.spend(budget, KNOWN)
        # The aged-out attempt is gone; the t+0.6 and t+1.2 attempts remain.
        assert ri.zcard(key) == 2


@pytest.mark.unit
class TestIdentifier:
    def test_normalisation_trims_and_lowercases(self):
        assert account_throttle.normalise_identifier("  User@Example.COM\n") == "user@example.com"

    def test_a_missing_invalid_or_non_text_identifier_has_no_key(self):
        for value in (None, False, "", "   ", ["a@b.c"], "not-an-email", "a@"):
            assert account_throttle.account_ident(value) is None

    def test_the_key_depends_on_the_server_secret(self):
        with override_settings(SECRET_KEY="first-secret-value-for-the-test"):
            first = account_throttle.account_ident("user@example.com")
        with override_settings(SECRET_KEY="second-secret-value-for-the-test"):
            second = account_throttle.account_ident("user@example.com")
        assert first != second
        assert len(first) == 64

    def test_each_rate_comes_from_its_setting(self):
        with override_settings(ACCOUNT_SIGNIN_RATE_LIMIT="7/hour", ACCOUNT_MAGIC_RATE_LIMIT="8/day"):
            assert account_throttle.budget_rate("account") == (7, 3600)
            assert account_throttle.budget_rate("magic") == (8, 86400)
        with override_settings(ADMIN_SIGNIN_RATE_LIMIT="3/minute"):
            assert account_throttle.budget_rate("admin") == (3, 60)
