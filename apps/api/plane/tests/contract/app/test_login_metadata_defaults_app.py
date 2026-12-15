# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sign-in and sign-out record their metadata without failing on a missing value.

The sign-in columns (last_login_uagent, last_login_ip, last_logout_ip) are NOT
NULL. A request without a User-Agent signs in and records "", and an oversized
User-Agent is recorded truncated. The app, space and God Mode paths all apply
this; sign-in semantics are otherwise unchanged. Profile values a provider
leaves empty (a null avatar or name) are stored as "", on sign-up and on a
synced sign-in.
"""

import time
import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.utils import timezone

from plane.db.models import User
from plane.authentication.views.app.gitlab import GITLAB_TRANSACTION_APP
from plane.license.models import Instance, InstanceAdmin, InstanceConfiguration
from plane.tests.support.webauthn_device import SoftwareAuthenticator
from plane.tests.unit.ext.test_admin_webauthn_end_to_end import WEBAUTHN_SETTINGS, _register
from plane.utils.ip_address import MAX_USER_AGENT_LENGTH

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture(autouse=True)
def clear_throttle_state():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def setup_instance(db):
    instance_id = uuid.uuid4() if not Instance.objects.exists() else Instance.objects.first().id
    instance, _ = Instance.objects.update_or_create(
        id=instance_id,
        defaults={
            "instance_name": "Test Instance",
            "instance_id": str(uuid.uuid4()),
            "current_version": "1.0.0",
            "domain": "http://localhost:8000",
            "last_checked_at": timezone.now(),
            "is_setup_done": True,
        },
    )
    return instance


@pytest.fixture
def user(db, setup_instance):
    user = User.objects.create(email="metadata@plane.so", username=uuid.uuid4().hex, is_password_autoset=False)
    user.set_password(PASSWORD)
    user.save()
    return user


def _no_user_agent_client():
    client = Client()
    # The test client sends no User-Agent unless one is given; make sure of it.
    client.defaults.pop("HTTP_USER_AGENT", None)
    return client


def _error_code(response):
    return parse_qs(urlparse(response.url).query).get("error_code")


def _sign_in(client, path, email, **extra):
    response = client.post(path, {"email": email, "password": PASSWORD}, **extra)
    assert response.status_code == 302
    assert _error_code(response) is None, response.url
    return response


@pytest.mark.contract
@pytest.mark.django_db
class TestSignInWithoutUserAgent:
    @pytest.mark.parametrize("path", ["/auth/sign-in/", "/auth/spaces/sign-in/"])
    def test_sign_in_succeeds_and_records_empty_user_agent(self, user, path):
        client = _no_user_agent_client()

        _sign_in(client, path, user.email)

        user.refresh_from_db()
        assert user.last_login_uagent == ""
        assert client.session.get("_auth_user_id") == str(user.id)
        assert client.session["device_info"]["user_agent"] == ""

    @pytest.mark.parametrize("path", ["/auth/sign-in/", "/auth/spaces/sign-in/"])
    def test_oversized_user_agent_is_truncated(self, user, path):
        client = Client(HTTP_USER_AGENT="Mozilla/5.0 " + "x" * 10_000)

        _sign_in(client, path, user.email)

        user.refresh_from_db()
        assert len(user.last_login_uagent) == MAX_USER_AGENT_LENGTH
        assert user.last_login_uagent.startswith("Mozilla/5.0 x")

    def test_user_agent_is_still_recorded(self, user):
        client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")

        _sign_in(client, "/auth/sign-in/", user.email)

        user.refresh_from_db()
        assert user.last_login_uagent == "Mozilla/5.0 test"

    @pytest.mark.parametrize(
        "sign_in, sign_out",
        [("/auth/sign-in/", "/auth/sign-out/"), ("/auth/spaces/sign-in/", "/auth/spaces/sign-out/")],
    )
    def test_sign_out_without_user_agent(self, user, sign_in, sign_out):
        client = _no_user_agent_client()
        _sign_in(client, sign_in, user.email)

        response = client.post(sign_out)

        # Sign-out redirects even when its write fails, so the write is checked.
        assert response.status_code == 302
        user.refresh_from_db()
        assert user.last_logout_time is not None
        assert user.last_logout_ip is not None
        assert "_auth_user_id" not in client.session


@pytest.mark.contract
@pytest.mark.django_db
class TestGodModeWithoutUserAgent:
    @override_settings(ADMIN_WEBAUTHN_REQUIRED=False)
    def test_admin_password_sign_in_records_empty_user_agent(self, user, setup_instance):
        InstanceAdmin.objects.create(instance=setup_instance, user=user, role=20)
        client = _no_user_agent_client()

        _sign_in(client, "/api/instances/admins/sign-in/", user.email)

        user.refresh_from_db()
        assert user.last_login_uagent == ""
        assert user.last_login_time is not None

    @override_settings(**WEBAUTHN_SETTINGS)
    def test_admin_security_key_sign_in_and_sign_out_record_empty_user_agent(self, user, setup_instance):
        InstanceAdmin.objects.create(instance=setup_instance, user=user, role=20)
        client = Client(HTTP_HOST="localhost:8000")
        client.defaults.pop("HTTP_USER_AGENT", None)
        _sign_in(client, "/api/instances/admins/sign-in/", user.email)

        response = _register(client, SoftwareAuthenticator())

        assert response.status_code == 200, response.content
        user.refresh_from_db()
        assert user.last_login_uagent == ""
        assert user.last_login_time is not None

        client.post("/api/instances/admins/sign-out/")

        user.refresh_from_db()
        assert user.last_logout_time is not None

    def test_admin_sign_up_records_empty_user_agent(self, setup_instance):
        Instance.objects.filter(pk=setup_instance.pk).update(is_setup_done=False)
        client = _no_user_agent_client()

        response = client.post(
            "/api/instances/admins/sign-up/",
            {
                "email": "first-admin@plane.so",
                "password": PASSWORD,
                "first_name": "First",
                "last_name": "Admin",
                "company_name": "Hangar",
            },
        )

        assert response.status_code == 302
        assert _error_code(response) is None, response.url
        admin = User.objects.get(email="first-admin@plane.so")
        assert admin.last_login_uagent == ""


GITLAB_EMAIL = "gitlab-user@plane.so"


@pytest.fixture
def gitlab_sync(db, setup_instance):
    for key, value in (
        ("GITLAB_CLIENT_ID", "gitlab-client"),
        ("GITLAB_CLIENT_SECRET", "gitlab-secret"),
        ("GITLAB_HOST", "https://gitlab.example.com"),
        ("IS_GITLAB_ENABLED", "1"),
        ("ENABLE_GITLAB_SYNC", "1"),
        ("ENABLE_SIGNUP", "1"),
    ):
        InstanceConfiguration.objects.update_or_create(
            key=key, defaults={"value": value, "category": "GITLAB", "is_encrypted": False}
        )


def _gitlab_callback(profile):
    """Run the GitLab callback with a canned token and profile; no network."""
    client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")
    session = client.session
    session[GITLAB_TRANSACTION_APP] = {
        "state": "expected-state",
        "host": "http://localhost",
        "next_path": None,
        "created_at": time.time(),
    }
    session.save()
    user_info = {"id": 4242, "email": GITLAB_EMAIL, "confirmed_at": "2026-01-01T00:00:00Z", **profile}
    with (
        patch(
            "plane.authentication.provider.oauth.gitlab.GitLabOAuthProvider.get_user_token",
            return_value={"access_token": "gitlab-access"},
        ),
        patch(
            "plane.authentication.provider.oauth.gitlab.GitLabOAuthProvider.get_user_response",
            return_value=user_info,
        ),
    ):
        response = client.get("/auth/gitlab/callback/", {"code": "oauth-code", "state": "expected-state"})
    assert response.status_code == 302
    assert _error_code(response) is None, response.url
    return client


@pytest.mark.contract
@pytest.mark.django_db
class TestProviderProfileWithoutValues:
    def test_sign_up_with_null_avatar_and_names(self, gitlab_sync):
        client = _gitlab_callback({"avatar_url": None, "name": None, "family_name": None})

        user = User.objects.get(email=GITLAB_EMAIL)
        assert (user.avatar, user.first_name, user.last_name) == ("", "", "")
        assert client.session.get("_auth_user_id") == str(user.id)

    def test_synced_sign_in_with_null_avatar(self, gitlab_sync):
        existing = User.objects.create(
            email=GITLAB_EMAIL,
            username=uuid.uuid4().hex,
            first_name="Old",
            avatar="https://example.com/old.png",
            last_login_medium="gitlab",
            is_password_autoset=True,
        )
        existing.set_unusable_password()
        existing.save()

        client = _gitlab_callback({"avatar_url": None, "name": "New Name", "family_name": None})

        existing.refresh_from_db()
        assert existing.avatar == ""
        assert (existing.first_name, existing.last_name) == ("New Name", "")
        assert client.session.get("_auth_user_id") == str(existing.id)
