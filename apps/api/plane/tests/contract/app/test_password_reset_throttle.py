# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Password resets and in-session password checks are limited (FORK.md row 224).

- A forgotten-password request spends the ``reset`` budget of the submitted
  email, after the per-address limit and before anything else. Known and unknown
  emails spend and are refused alike, and the refusal is the per-address one.
- Setting a password from a reset link is limited per client address, in its
  own scope, before the link is checked.
- A signed-in request that submits the current password spends the account's
  in-session budget before the password is checked, wherever it comes from.
"""

import uuid
from contextlib import contextmanager
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, override_settings
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from plane.authentication import account_throttle
from plane.authentication.rate_limit import AuthenticationThrottle, PasswordResetThrottle
from plane.db.models import Profile, User
from plane.settings.redis import redis_instance
from plane.tests.contract.app import test_google_auth as _google_auth
from plane.tests.contract.app.test_account_signin_throttle import _clear_budgets, _fresh_address

setup_instance = _google_auth.setup_instance

KNOWN = "reset-known@plane.so"
UNKNOWN = "reset-nobody@plane.so"
PASSWORD = "correct-horse-battery-staple-42"
RATE_LIMITED = "5900"
INVALID_TOKEN = "5125"
FORGOT_URLS = ["/auth/forgot-password/", "/auth/spaces/forgot-password/"]
RESET_URLS = {
    "/auth/reset-password/{uidb64}/{token}/": "/accounts/reset-password",
    "/auth/spaces/reset-password/{uidb64}/{token}/": "/accounts/reset-password/",
}
SIGN_IN_URL = "/auth/sign-in/"
CHANGE_URL = "/auth/change-password/"
KEY_URL = "/api/users/me/email-security/keys/{key_id}/"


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
    Profile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def mail():
    """Both forgot-password endpoints with mail delivery on and the send captured."""
    with (
        patch("plane.authentication.views.app.password_management.is_email_delivery_configured", return_value=True),
        patch("plane.authentication.views.space.password_management.is_email_delivery_configured", return_value=True),
        patch("plane.authentication.views.app.password_management.forgot_password.delay") as app_mail,
        patch("plane.authentication.views.space.password_management.forgot_password.delay") as space_mail,
    ):
        yield lambda: [*app_mail.call_args_list, *space_mail.call_args_list]


@contextmanager
def _rates(reset="2/hour", account="1000/hour", address="1000/minute", reset_link="1000/minute", session="1000/hour"):
    with (
        override_settings(
            ACCOUNT_RESET_RATE_LIMIT=reset,
            ACCOUNT_SIGNIN_RATE_LIMIT=account,
            SESSION_PASSWORD_RATE_LIMIT=session,
        ),
        patch.object(AuthenticationThrottle, "rate", address),
        patch.object(PasswordResetThrottle, "rate", reset_link),
    ):
        yield


def _forgot(url, email, address=None):
    return APIClient().post(url, {"email": email}, format="json", HTTP_X_FORWARDED_FOR=address or _fresh_address())


def _address_refusal(url):
    with _rates(reset="1000/hour", address="1/minute"):
        _forgot(url, "first@plane.so", address="203.0.113.7")
        refusal = _forgot(url, "second@plane.so", address="203.0.113.7")
    cache.clear()
    _clear_budgets()
    assert refusal.status_code == 429
    return refusal


def _query(response):
    return parse_qs(urlsplit(response["Location"]).query)


# -- Forgotten-password requests ---------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("email", [KNOWN, UNKNOWN])
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_each_forgot_route_refuses_once_the_reset_budget_is_spent(setup_instance, known_user, mail, url, email):
    expected = _address_refusal(url)

    with _rates():
        allowed = [_forgot(url, email) for _ in range(2)]
        refused = _forgot(url, email)

    assert [response.status_code for response in allowed] == [200, 200]
    assert refused.status_code == 429
    # Same body and wait as the per-address refusal.
    assert refused.json() == expected.json()
    assert refused.json()["error_message"] == "RATE_LIMIT_EXCEEDED"
    assert refused.headers.get("Retry-After") == expected.headers.get("Retry-After") == "60"


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url", FORGOT_URLS)
def test_known_and_unknown_emails_are_answered_and_refused_alike(setup_instance, known_user, mail, url):
    with _rates():
        known = [_forgot(url, KNOWN) for _ in range(3)]
        unknown = [_forgot(url, UNKNOWN) for _ in range(3)]

    for answered_known, answered_unknown in zip(known, unknown):
        assert answered_known.status_code == answered_unknown.status_code
        assert answered_known.json() == answered_unknown.json()
        assert answered_known.headers.get("Retry-After") == answered_unknown.headers.get("Retry-After")
    assert [response.status_code for response in known] == [200, 200, 429]


@pytest.mark.contract
@pytest.mark.django_db
def test_a_refused_request_sends_no_email(setup_instance, known_user, mail):
    with _rates(reset="1/hour"):
        first = _forgot(FORGOT_URLS[0], KNOWN)
        refused = _forgot(FORGOT_URLS[0], KNOWN)

    assert first.status_code == 200
    assert refused.status_code == 429
    assert len(mail()) == 1


@pytest.mark.contract
@pytest.mark.django_db
def test_the_email_is_normalised_for_the_budget_and_the_lookup(setup_instance, known_user, mail):
    with _rates():
        first = _forgot(FORGOT_URLS[0], "  Reset-Known@PLANE.so ")
        second = _forgot(FORGOT_URLS[1], KNOWN.upper())
        third = _forgot(FORGOT_URLS[0], f"\t{KNOWN} ")

    assert [first.status_code, second.status_code, third.status_code] == [200, 200, 429]
    # The mixed-case address found the account, as sign-in would.
    sent = mail()
    assert len(sent) == 2
    assert all(call.args[1] == KNOWN for call in sent)


@pytest.mark.contract
@pytest.mark.django_db
def test_an_invalid_email_spends_nothing_and_meets_the_views_own_refusal(setup_instance, mail):
    with _rates(reset="1/hour"):
        responses = [_forgot(FORGOT_URLS[0], "not-an-email") for _ in range(3)]

    assert [response.status_code for response in responses] == [400, 400, 400]
    assert all(response.json()["error_message"] == "INVALID_EMAIL" for response in responses)
    assert list(redis_instance().scan_iter(f"{account_throttle.KEY_PREFIX}:*")) == []


@pytest.mark.contract
@pytest.mark.django_db
def test_the_app_and_published_boards_share_one_budget(setup_instance, known_user, mail):
    with _rates():
        _forgot(FORGOT_URLS[0], KNOWN)
        _forgot(FORGOT_URLS[1], KNOWN)
        refused = _forgot(FORGOT_URLS[0], KNOWN)

    assert refused.status_code == 429


@pytest.mark.contract
@pytest.mark.django_db
def test_the_reset_and_sign_in_budgets_stay_apart(setup_instance, known_user, mail):
    with _rates(reset="1/hour", account="1/hour"):
        _forgot(FORGOT_URLS[0], KNOWN)
        assert _forgot(FORGOT_URLS[0], KNOWN).status_code == 429
        # A spent reset budget leaves password sign-in open...
        first_sign_in = Client().post(
            SIGN_IN_URL, {"email": KNOWN, "password": "wrong"}, HTTP_X_FORWARDED_FOR=_fresh_address()
        )
        refused_sign_in = Client().post(
            SIGN_IN_URL, {"email": KNOWN, "password": "wrong"}, HTTP_X_FORWARDED_FOR=_fresh_address()
        )
    assert _query(first_sign_in).get("error_code") != [RATE_LIMITED]
    assert _query(refused_sign_in).get("error_code") == [RATE_LIMITED]

    _clear_budgets()
    with _rates(reset="1/hour", account="1/hour"):
        Client().post(SIGN_IN_URL, {"email": KNOWN, "password": "wrong"}, HTTP_X_FORWARDED_FOR=_fresh_address())
        # ...and a spent sign-in budget leaves the reset request open.
        assert _forgot(FORGOT_URLS[0], KNOWN).status_code == 200


@pytest.mark.contract
@pytest.mark.django_db
def test_the_per_address_limit_still_applies_and_its_refusal_spends_nothing(setup_instance, known_user, mail):
    with _rates(reset="1/hour", address="1/minute"):
        _forgot(FORGOT_URLS[0], "other@plane.so", address="203.0.113.30")
        refused_by_address = _forgot(FORGOT_URLS[0], KNOWN, address="203.0.113.30")
        from_elsewhere = _forgot(FORGOT_URLS[0], KNOWN, address="203.0.113.31")

    assert refused_by_address.status_code == 429
    assert from_elsewhere.status_code == 200


@pytest.mark.contract
@pytest.mark.django_db
def test_the_redis_key_holds_no_email(setup_instance, known_user, mail):
    with _rates():
        _forgot(FORGOT_URLS[0], f"  {KNOWN.upper()} ")

    keys = [key.decode() for key in redis_instance().scan_iter(f"{account_throttle.KEY_PREFIX}:*")]
    assert keys == [f"hangar:signin_budget:account_reset:{account_throttle.account_ident(KNOWN)}"]
    assert "@" not in keys[0]


@pytest.mark.contract
@pytest.mark.django_db
def test_the_command_clears_the_reset_scope(setup_instance, known_user, mail, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", settings.SECRET_KEY)
    with _rates(reset="1/hour"):
        _forgot(FORGOT_URLS[0], KNOWN)
        account_throttle.spend("account", KNOWN)
        assert _forgot(FORGOT_URLS[0], KNOWN).status_code == 429
        out = StringIO()
        call_command("clear_signin_budget", KNOWN, "--scope", "reset", stdout=out)
        reopened = _forgot(FORGOT_URLS[0], KNOWN)

    assert "Cleared 1" in out.getvalue()
    assert reopened.status_code == 200
    ident = account_throttle.account_ident(KNOWN)
    assert redis_instance().exists(account_throttle.budget_key("account", ident))


# -- Setting a password from a reset link ------------------------------------


def _reset_post(url, user, token, address):
    uidb64 = urlsafe_base64_encode(smart_bytes(user.id))
    return Client().post(
        url.format(uidb64=uidb64, token=token),
        {"password": "Tr0ub4dor&3-quite-long-reset"},
        HTTP_X_FORWARDED_FOR=address,
    )


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("url,page", sorted(RESET_URLS.items()))
def test_the_reset_link_is_limited_per_address_before_it_is_checked(known_user, url, page):
    with (
        _rates(reset_link="2/minute"),
        patch.object(PasswordResetTokenGenerator, "check_token", autospec=True, return_value=False) as check,
    ):
        allowed = [_reset_post(url, known_user, "bad-token", "203.0.113.40") for _ in range(2)]
        refused = _reset_post(url, known_user, "bad-token", "203.0.113.40")
        elsewhere = _reset_post(url, known_user, "bad-token", "203.0.113.41")

    assert all(_query(response)["error_code"] == [INVALID_TOKEN] for response in allowed)
    assert refused.status_code == 302
    assert _query(refused)["error_code"] == [RATE_LIMITED]
    assert _query(refused)["error_message"] == ["RATE_LIMIT_EXCEEDED"]
    # The same reset page as any other refusal of the link.
    assert urlsplit(refused["Location"]).path.endswith(page)
    assert urlsplit(refused["Location"]).path == urlsplit(allowed[0]["Location"]).path
    assert _query(elsewhere)["error_code"] == [INVALID_TOKEN]
    # The refused attempt never reached the token check.
    assert check.call_count == 3


@pytest.mark.contract
@pytest.mark.django_db
def test_the_reset_link_limit_has_its_own_scope(setup_instance, known_user):
    url = next(iter(RESET_URLS))
    with _rates(reset_link="1/minute", address="1/minute"):
        _reset_post(url, known_user, "bad-token", "203.0.113.50")
        assert _query(_reset_post(url, known_user, "bad-token", "203.0.113.50"))["error_code"] == [RATE_LIMITED]
        # The sign-in limit of the same address is untouched.
        sign_in = Client().post(SIGN_IN_URL, {"email": KNOWN, "password": "wrong"}, HTTP_X_FORWARDED_FOR="203.0.113.50")

    assert _query(sign_in).get("error_code") != [RATE_LIMITED]


@pytest.mark.contract
@pytest.mark.django_db
def test_a_valid_link_still_sets_the_password(known_user):
    url = next(iter(RESET_URLS))
    token = PasswordResetTokenGenerator().make_token(known_user)
    with _rates(reset_link="2/minute"):
        response = _reset_post(url, known_user, token, "203.0.113.60")

    assert "error_code" not in _query(response)
    known_user.refresh_from_db()
    assert known_user.check_password("Tr0ub4dor&3-quite-long-reset")


# -- In-session password checks ----------------------------------------------


def _session(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _change(client, old_password="wrong-password", address=None):
    data = {"new_password": "Tr0ub4dor&3-quite-long-new"}
    if old_password is not None:
        data["old_password"] = old_password
    return client.post(CHANGE_URL, data, format="json", HTTP_X_FORWARDED_FOR=address or _fresh_address())


@pytest.mark.contract
@pytest.mark.django_db
def test_change_password_is_limited_per_account_from_any_address(known_user):
    client = _session(known_user)
    with _rates(session="2/hour"):
        responses = [_change(client) for _ in range(3)]

    assert [response.status_code for response in responses] == [400, 400, 429]
    assert responses[0].json()["error_message"] == "INCORRECT_OLD_PASSWORD"
    assert responses[2].json()["error_message"] == "RATE_LIMIT_EXCEEDED"
    assert responses[2].headers["Retry-After"] == "3600"


@pytest.mark.contract
@pytest.mark.django_db
def test_a_refused_check_never_reaches_the_password(known_user):
    client = _session(known_user)
    with _rates(session="2/hour"), patch.object(User, "check_password", return_value=False) as check:
        responses = [_change(client, old_password=f"guess-{index}") for index in range(4)]

    assert [response.status_code for response in responses] == [400, 400, 429, 429]
    assert check.call_count == 2


@pytest.mark.contract
@pytest.mark.django_db
def test_a_request_without_the_current_password_spends_nothing(known_user):
    client = _session(known_user)
    with _rates(session="1/hour"):
        missing = [_change(client, old_password=None) for _ in range(3)]
        checked = _change(client)

    assert all(response.json()["error_message"] == "MISSING_PASSWORD" for response in missing)
    assert checked.json()["error_message"] == "INCORRECT_OLD_PASSWORD"


@pytest.mark.contract
@pytest.mark.django_db
def test_a_correct_password_spends_the_budget_too(known_user):
    client = _session(known_user)
    with _rates(session="1/hour"):
        changed = _change(client, old_password=PASSWORD)
        refused = _change(client, old_password="Tr0ub4dor&3-quite-long-new")

    assert changed.status_code == 200
    assert refused.status_code == 429


@pytest.mark.contract
@pytest.mark.django_db
def test_every_in_session_check_shares_the_accounts_budget(known_user):
    client = _session(known_user)
    key_url = KEY_URL.format(key_id=uuid.uuid4())
    with _rates(session="2/hour"):
        changed = _change(client)
        removed = client.delete(key_url, {"password": "wrong-password"}, format="json")
        refused = _change(client)
        refused_removal = client.delete(key_url, {"password": "wrong-password"}, format="json")

    assert changed.status_code == 400
    assert removed.status_code == 403
    assert refused.status_code == 429
    assert refused_removal.status_code == 429


@pytest.mark.contract
@pytest.mark.django_db
def test_one_account_spending_its_budget_leaves_another_alone(known_user):
    other = User.objects.create(email="reset-other@plane.so", username=uuid.uuid4().hex, is_password_autoset=False)
    other.set_password(PASSWORD)
    other.save()
    with _rates(session="1/hour"):
        _change(_session(known_user))
        assert _change(_session(known_user)).status_code == 429
        assert _change(_session(other)).status_code == 400


@pytest.mark.contract
class TestSessionWindow:
    @pytest.mark.parametrize("rate,window", [("5/minute", 60), ("5/hour", 3600), ("5/day", 86400)])
    def test_the_key_expires_within_its_window(self, rate, window):
        user_id = uuid.uuid4()
        with override_settings(SESSION_PASSWORD_RATE_LIMIT=rate):
            assert account_throttle.spend_session_password(user_id)
        ttl = redis_instance().ttl(account_throttle.session_password_key(user_id))

        assert 0 < ttl <= window

    def test_the_window_slides(self):
        import time

        user_id = uuid.uuid4()
        with override_settings(SESSION_PASSWORD_RATE_LIMIT="1/second"):
            assert account_throttle.spend_session_password(user_id)
            assert not account_throttle.spend_session_password(user_id)
            time.sleep(1.1)
            assert account_throttle.spend_session_password(user_id)

    def test_the_rate_comes_from_its_setting(self):
        with override_settings(SESSION_PASSWORD_RATE_LIMIT="7/day"):
            assert account_throttle.session_password_rate() == (7, 86400)
        with override_settings(ACCOUNT_RESET_RATE_LIMIT="3/minute"):
            assert account_throttle.budget_rate("reset") == (3, 60)
