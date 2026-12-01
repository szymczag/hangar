# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The web app's reset form posts as a browser sends it, and Django's CSRF check holds (FORK.md row 229).

The web reset page (apps/web, ``/accounts/reset-password/``) posts a native form
to ``/auth/reset-password/<uidb64>/<token>/``, so the check applies in full: the
CSRF cookie and token, and the request's Origin. The page is served with
Referrer-Policy: strict-origin, under which a browser sends the page's origin;
under no-referrer it sends ``Origin: null``, which the check refuses.
"""

import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.cache import cache
from django.test import Client, override_settings
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode

from plane.db.models import Profile, User
from plane.tests.contract.app.test_account_signin_throttle import _clear_budgets, _fresh_address

WEB_ORIGIN = "https://hangar.test"
OTHER_ORIGIN = "https://elsewhere.example"
RESET_URL = "/auth/reset-password/{uidb64}/{token}/"
EMAIL = "web-reset@plane.so"
ORIGINAL = "original-Passw0rd-that-is-long"
NEW = "Tr0ub4dor&3-quite-long-reset"


@pytest.fixture(autouse=True)
def web_site():
    cache.clear()
    _clear_budgets()
    with override_settings(WEB_URL=WEB_ORIGIN, APP_BASE_URL=WEB_ORIGIN, CSRF_TRUSTED_ORIGINS=[WEB_ORIGIN]):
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


def _browser_post(user, origin, with_token=True):
    client = Client(enforce_csrf_checks=True)
    csrf_token = client.get("/auth/get-csrf-token/").json()["csrf_token"]
    data = {"password": NEW}
    if with_token:
        data["csrfmiddlewaretoken"] = csrf_token
    return client.post(
        RESET_URL.format(
            uidb64=urlsafe_base64_encode(smart_bytes(user.id)), token=PasswordResetTokenGenerator().make_token(user)
        ),
        data,
        HTTP_ORIGIN=origin,
        HTTP_X_FORWARDED_FOR=_fresh_address(),
    )


def _assert_refused(response, user):
    # CSRF_FAILURE_VIEW renders its page instead of running the view: no
    # redirect, and the password is unchanged.
    assert response.status_code != 302
    assert "csrf_failure.html" in [template.name for template in response.templates]
    user.refresh_from_db()
    assert user.check_password(ORIGINAL)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_from_the_web_origin_passes_the_csrf_check(user):
    response = _browser_post(user, WEB_ORIGIN)

    assert response.status_code == 302, response
    location = urlsplit(response["Location"])
    assert f"{location.scheme}://{location.netloc}" == WEB_ORIGIN
    assert location.path == "/sign-in"
    assert parse_qs(location.query) == {"success": ["True"]}
    user.refresh_from_db()
    assert user.check_password(NEW)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_with_a_null_origin_is_refused(user):
    """What a page served with Referrer-Policy: no-referrer would send."""
    _assert_refused(_browser_post(user, "null"), user)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_from_another_origin_is_refused(user):
    _assert_refused(_browser_post(user, OTHER_ORIGIN), user)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_form_post_without_the_csrf_token_is_refused(user):
    _assert_refused(_browser_post(user, WEB_ORIGIN, with_token=False), user)
