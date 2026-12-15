# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sign-in and sign-out record their metadata without failing on a missing header.

The sign-in columns (last_login_uagent, last_login_ip, last_logout_ip) are NOT
NULL. A request without a User-Agent signs in and records "", and an oversized
User-Agent is recorded truncated. The app, space and God Mode paths all apply
this; sign-in semantics are otherwise unchanged.
"""

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.utils import timezone

from plane.db.models import User
from plane.license.models import Instance, InstanceAdmin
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
