# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Only a session from the instance-console sign-in opens the admin API.

The middleware picks the admin cookie by path. With ADMIN_WEBAUTHN_REQUIRED off
there is no second-factor marker to require, so a signed-in session there must
also carry the console marker that only the console sign-in sets: an instance
admin's application session key sent as the admin cookie is signed out.
"""

from uuid import uuid4

import pytest
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from plane.db.models import User
from plane.ext.auth.sessions import mint_admin_session, mint_app_session
from plane.license.models import Instance, InstanceAdmin

PASSWORD = "Admin-pass-123!"
ADMIN_PATHS = ["/api/instances/admins/me/", "/api/instances/configurations/"]


def browser():
    return Client(HTTP_USER_AGENT="Mozilla/5.0")


@pytest.fixture(autouse=True)
def _clear_throttle():
    cache.delete_pattern("throttle_authentication_*")
    yield
    cache.delete_pattern("throttle_authentication_*")


@pytest.fixture
def webauthn_off(settings):
    settings.ADMIN_WEBAUTHN_REQUIRED = False


@pytest.fixture
def admin(db):
    instance = Instance.objects.create(
        instance_name="Test Instance",
        instance_id=str(uuid4()),
        current_version="1.0.0",
        domain="http://localhost:8000",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )
    user = User.objects.create(email="god@plane.so", username="god", is_active=True, is_email_verified=True)
    user.set_password(PASSWORD)
    user.save()
    InstanceAdmin.objects.create(user=user, instance=instance, role=20)
    return user


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.usefixtures("webauthn_off")
class TestAdminSessionScope:
    @pytest.mark.parametrize("path", ADMIN_PATHS)
    def test_app_session_sent_as_admin_cookie_is_refused(self, admin, path):
        replay = browser()
        replay.cookies[settings.ADMIN_SESSION_COOKIE_NAME] = mint_app_session(admin)

        assert replay.get(path).status_code in (401, 403)

    @pytest.mark.parametrize("path", ADMIN_PATHS)
    def test_console_sign_in_session_is_accepted(self, admin, path):
        client = browser()
        response = client.post("/api/instances/admins/sign-in/", {"email": admin.email, "password": PASSWORD})
        assert "error_code" not in response.url

        assert client.get(path).status_code == 200

    def test_minted_console_session_is_accepted(self, admin):
        client = browser()
        client.cookies[settings.ADMIN_SESSION_COOKIE_NAME] = mint_admin_session(admin)

        assert client.get(ADMIN_PATHS[0]).status_code == 200
