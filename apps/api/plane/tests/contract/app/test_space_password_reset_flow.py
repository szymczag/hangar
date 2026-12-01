# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A space reset link opens a page space serves, and every answer returns to space (FORK.md row 228).

- The mail a space request sends links to ``<space base>/accounts/reset-password/``,
  the page apps/space serves (apps/space/app/routes.ts).
- The space reset endpoint sends every refusal (bad link, weak or missing
  password, rate limit) back to that same page with an ``error_code``, and never
  with the link's uid or token in the address.
- A reset that succeeds lands on space's sign-in page with ``success=True``.
- The whole flow -- request, link, new password, sign-in -- holds end to end.
"""

import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.cache import cache
from django.test import Client, override_settings
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from plane.authentication.rate_limit import PasswordResetThrottle
from plane.db.models import Profile, User
from plane.tests.contract.app import test_google_auth as _google_auth
from plane.tests.contract.app.test_account_signin_throttle import _clear_budgets, _fresh_address
from plane.tests.support.reset_mail import reset_link, reset_link_params, reset_mail

setup_instance = _google_auth.setup_instance

SITE = "https://hangar.test"
SPACE_PAGE = "/spaces/accounts/reset-password/"
SPACE_SIGN_IN = "/spaces/"
SPACE_RESET_URL = "/auth/spaces/reset-password/{uidb64}/{token}/"
EMAIL = "space-reset@plane.so"
ORIGINAL = "original-Passw0rd-that-is-long"
NEW = "Tr0ub4dor&3-quite-long-reset"
INVALID_TOKEN = "5125"
PASSWORD_TOO_WEAK = "5021"
INVALID_PASSWORD = "5020"
RATE_LIMITED = "5900"


@pytest.fixture(autouse=True)
def space_site():
    cache.clear()
    _clear_budgets()
    with override_settings(WEB_URL=SITE, APP_BASE_URL=SITE, SPACE_BASE_URL=None, SPACE_BASE_PATH="/spaces/"):
        yield
    cache.clear()
    _clear_budgets()


@pytest.fixture
def user(db):
    user = User.objects.create(email=EMAIL, username=uuid.uuid4().hex, is_password_autoset=False)
    user.set_password(ORIGINAL)
    user.save()
    Profile.objects.get_or_create(user=user)
    return user


def _uid(user):
    return urlsafe_base64_encode(smart_bytes(user.id))


def _post(uidb64, token, data):
    return Client().post(
        SPACE_RESET_URL.format(uidb64=uidb64, token=token), data, HTTP_X_FORWARDED_FOR=_fresh_address()
    )


def _location(response):
    assert response.status_code == 302, response
    location = urlsplit(response["Location"])
    return location, parse_qs(location.query)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_space_request_mails_a_link_to_the_space_reset_page(setup_instance, user):
    with reset_mail() as mail:
        response = APIClient().post(
            "/auth/spaces/forgot-password/", {"email": EMAIL}, format="json", HTTP_X_FORWARDED_FOR=_fresh_address()
        )

    assert response.status_code == 200
    (sent,) = mail.sent
    link = urlsplit(reset_link(sent))
    assert f"{link.scheme}://{link.netloc}" == SITE
    assert link.path == SPACE_PAGE
    assert set(parse_qs(link.query)) == {"uidb64", "token", "email"}


@pytest.mark.contract
@pytest.mark.django_db
def test_the_space_flow_ends_on_the_space_sign_in(setup_instance, user):
    with reset_mail() as mail:
        APIClient().post(
            "/auth/spaces/forgot-password/", {"email": EMAIL}, format="json", HTTP_X_FORWARDED_FOR=_fresh_address()
        )
    uidb64, token = reset_link_params(mail.sent[0])

    location, query = _location(_post(uidb64, token, {"password": NEW}))

    assert location.path == SPACE_SIGN_IN
    assert query == {"success": ["True"]}
    user.refresh_from_db()
    assert user.check_password(NEW)

    # The link is spent: a second use returns to the reset page with the uniform refusal.
    location, query = _location(_post(uidb64, token, {"password": ORIGINAL}))
    assert location.path == SPACE_PAGE
    assert query["error_code"] == [INVALID_TOKEN]


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize(
    "case,expected",
    [
        ("unknown uid", INVALID_TOKEN),
        ("bad token", INVALID_TOKEN),
        ("no password", INVALID_PASSWORD),
        ("weak password", PASSWORD_TOO_WEAK),
    ],
)
def test_every_refusal_returns_to_the_space_reset_page_without_the_link(user, case, expected):
    uidb64 = _uid(user)
    token = PasswordResetTokenGenerator().make_token(user)
    data = {"password": NEW}
    if case == "unknown uid":
        uidb64 = urlsafe_base64_encode(smart_bytes(uuid.uuid4()))
    elif case == "bad token":
        token = "1-deadbeef"
    elif case == "no password":
        data = {}
    elif case == "weak password":
        data = {"password": "short"}

    response = _post(uidb64, token, data)
    location, query = _location(response)

    assert f"{location.scheme}://{location.netloc}" == SITE
    assert location.path == SPACE_PAGE
    assert query["error_code"] == [expected]
    assert uidb64 not in response["Location"]
    assert token not in response["Location"]
    user.refresh_from_db()
    assert user.check_password(ORIGINAL)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_rate_limited_answer_returns_to_the_space_reset_page(user):
    uidb64 = _uid(user)
    token = PasswordResetTokenGenerator().make_token(user)
    with (
        patch.object(PasswordResetThrottle, "rate", "1/minute"),
        patch.object(PasswordResetTokenGenerator, "check_token", autospec=True, return_value=False) as check,
    ):
        first = Client().post(
            SPACE_RESET_URL.format(uidb64=uidb64, token=token), {"password": NEW}, HTTP_X_FORWARDED_FOR="203.0.113.90"
        )
        refused = Client().post(
            SPACE_RESET_URL.format(uidb64=uidb64, token=token), {"password": NEW}, HTTP_X_FORWARDED_FOR="203.0.113.90"
        )

    assert _location(first)[1]["error_code"] == [INVALID_TOKEN]
    location, query = _location(refused)
    assert location.path == SPACE_PAGE
    assert query["error_code"] == [RATE_LIMITED]
    assert token not in refused["Location"]
    # The refused attempt never reached the token check.
    assert check.call_count == 1


@pytest.mark.contract
@pytest.mark.django_db
def test_a_configured_space_origin_is_used_for_every_answer(user):
    with override_settings(SPACE_BASE_URL="https://space.hangar.test", SPACE_BASE_PATH="/spaces"):
        refused = _post(_uid(user), "1-deadbeef", {"password": NEW})
        token = PasswordResetTokenGenerator().make_token(user)
        reset = _post(_uid(user), token, {"password": NEW})

    assert refused["Location"].startswith("https://space.hangar.test/spaces/accounts/reset-password/?")
    assert reset["Location"] == "https://space.hangar.test/spaces/?success=True"


# -- The form's POST as a browser sends it -------------------------------------
#
# The reset page posts a native form, so Django's CSRF check applies in full:
# the CSRF cookie and token, and the request's Origin. The page is served with
# Referrer-Policy: strict-origin, under which a browser sends the page's origin;
# under no-referrer it sends `Origin: null`, which the check refuses.


def _browser_post(uidb64, token, origin):
    client = Client(enforce_csrf_checks=True)
    csrf_token = client.get("/auth/get-csrf-token/").json()["csrf_token"]
    response = client.post(
        SPACE_RESET_URL.format(uidb64=uidb64, token=token),
        {"password": NEW, "csrfmiddlewaretoken": csrf_token},
        HTTP_ORIGIN=origin,
        HTTP_X_FORWARDED_FOR=_fresh_address(),
    )
    return response


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_from_the_space_origin_passes_the_csrf_check(user):
    token = PasswordResetTokenGenerator().make_token(user)
    with override_settings(CSRF_TRUSTED_ORIGINS=[SITE]):
        response = _browser_post(_uid(user), token, SITE)

    location, query = _location(response)
    assert location.path == SPACE_SIGN_IN
    assert query == {"success": ["True"]}
    user.refresh_from_db()
    assert user.check_password(NEW)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_with_a_null_origin_is_refused(user):
    """What a page served with Referrer-Policy: no-referrer would send."""
    token = PasswordResetTokenGenerator().make_token(user)
    with override_settings(CSRF_TRUSTED_ORIGINS=[SITE]):
        response = _browser_post(_uid(user), token, "null")

    # CSRF_FAILURE_VIEW renders its page instead of running the view: no
    # redirect, and the password is unchanged.
    assert response.status_code != 302
    assert "csrf_failure.html" in [template.name for template in response.templates]
    user.refresh_from_db()
    assert user.check_password(ORIGINAL)
