# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Imported pytest fixtures are requested by parameter name, which F811 misreads as redefinition.
# ruff: noqa: F811

"""Sign-in and sign-out metadata saves write only the columns they change.

Every UPDATE of the users table issued by a sign-in, a synced provider sign-in
or a sign-out names its columns, and none of them is the password. The app,
space and God Mode paths (password, first-admin sign-up, security key) all
apply this; the recorded values are unchanged.
"""

import re
import uuid
from unittest.mock import patch

import pytest
from django.db import connection
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext

from plane.authentication.utils.login import SIGN_IN_UPDATE_FIELDS, SIGN_OUT_UPDATE_FIELDS
from plane.db.models import User
from plane.license.models import Instance, InstanceAdmin
from plane.tests.contract.app.test_login_metadata_defaults_app import (  # noqa: F401 - fixtures
    GITLAB_EMAIL,
    PASSWORD,
    _gitlab_callback,
    _sign_in,
    clear_throttle_state,
    gitlab_sync,
    setup_instance,
    user,
)
from plane.tests.support.webauthn_device import SoftwareAuthenticator
from plane.tests.unit.ext.test_admin_webauthn_end_to_end import WEBAUTHN_SETTINGS, _register

USERS_UPDATE = re.compile(r'^UPDATE "users" SET (?P<assignments>.*?) WHERE "users"\."id" = ', re.DOTALL)
SIGN_IN = set(SIGN_IN_UPDATE_FIELDS)
ADAPTER_SIGN_IN = SIGN_IN | {"last_login_medium"}
SIGN_OUT = set(SIGN_OUT_UPDATE_FIELDS)
# Column names as they appear in SQL: the avatar_asset field is avatar_asset_id.
PROFILE_SYNC = {"first_name", "last_name", "display_name", "avatar", "avatar_asset_id", "updated_at"}
# django.contrib.auth.login() stamps last_login with update_fields itself.
DJANGO_LAST_LOGIN = {"last_login"}
# A provider sign-in of an account whose email is not yet verified proves it.
EMAIL_PROOF = {"is_email_verified", "updated_at"}


def _users_updates(context):
    """The column sets of every UPDATE of the users table, in order."""
    updates = []
    for query in context.captured_queries:
        match = USERS_UPDATE.match(query["sql"])
        if match:
            updates.append(set(re.findall(r'"(\w+)" = ', match.group("assignments"))))
    return updates


def _assert_only(updates, *allowed):
    assert updates, "no UPDATE of the users table was captured"
    for columns in updates:
        assert "password" not in columns, columns
        assert columns in allowed, columns


@pytest.mark.contract
@pytest.mark.django_db
class TestAppAndSpaceMetadataColumns:
    @pytest.mark.parametrize("path", ["/auth/sign-in/", "/auth/spaces/sign-in/"])
    def test_sign_in_writes_only_sign_in_columns(self, user, path):
        client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")

        with CaptureQueriesContext(connection) as context:
            _sign_in(client, path, user.email)

        updates = _users_updates(context)
        _assert_only(updates, ADAPTER_SIGN_IN, DJANGO_LAST_LOGIN)
        assert ADAPTER_SIGN_IN in updates
        user.refresh_from_db()
        assert user.check_password(PASSWORD)
        assert (user.last_login_uagent, user.last_login_medium, user.is_active) == ("Mozilla/5.0 test", "email", True)
        assert user.last_login_time is not None

    @pytest.mark.parametrize(
        "sign_in, sign_out",
        [("/auth/sign-in/", "/auth/sign-out/"), ("/auth/spaces/sign-in/", "/auth/spaces/sign-out/")],
    )
    def test_sign_out_writes_only_sign_out_columns(self, user, sign_in, sign_out):
        client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")
        _sign_in(client, sign_in, user.email)

        with CaptureQueriesContext(connection) as context:
            response = client.post(sign_out)

        assert response.status_code == 302
        assert _users_updates(context) == [SIGN_OUT]
        user.refresh_from_db()
        assert user.last_logout_time is not None
        assert user.check_password(PASSWORD)

    def test_inactive_provisioned_account_is_activated(self, user):
        User.objects.filter(pk=user.pk).update(is_active=False)

        with patch("plane.authentication.adapter.base.user_activation_email.delay"):
            _sign_in(Client(), "/auth/sign-in/", user.email)

        user.refresh_from_db()
        assert user.is_active is True


@pytest.mark.contract
@pytest.mark.django_db
class TestProviderMetadataColumns:
    def test_synced_sign_in_writes_only_profile_and_sign_in_columns(self, gitlab_sync):
        existing = User.objects.create(
            email=GITLAB_EMAIL,
            username=uuid.uuid4().hex,
            first_name="Old",
            avatar="https://example.com/old.png",
            last_login_medium="gitlab",
            is_password_autoset=True,
        )
        existing.set_password("an-unusable-looking-password")
        existing.save()
        stored_hash = existing.password

        with (
            patch("plane.bgtasks.file_asset_task.download_oauth_avatar.delay"),
            CaptureQueriesContext(connection) as context,
        ):
            _gitlab_callback({"avatar_url": "https://example.com/new.png", "name": "New", "family_name": "Name"})

        updates = _users_updates(context)
        _assert_only(updates, PROFILE_SYNC, ADAPTER_SIGN_IN, DJANGO_LAST_LOGIN, EMAIL_PROOF)
        assert PROFILE_SYNC in updates and ADAPTER_SIGN_IN in updates and EMAIL_PROOF in updates
        existing.refresh_from_db()
        assert existing.password == stored_hash
        assert existing.is_email_verified is True
        assert (existing.first_name, existing.last_name, existing.avatar) == (
            "New",
            "Name",
            "https://example.com/new.png",
        )
        assert existing.last_login_medium == "gitlab"

    def test_sign_up_keeps_the_provider_avatar(self, gitlab_sync):
        with (
            patch("plane.bgtasks.file_asset_task.download_oauth_avatar.delay") as download,
            CaptureQueriesContext(connection) as context,
        ):
            _gitlab_callback({"avatar_url": "https://example.com/avatar.png", "name": "New", "family_name": None})

        _assert_only(_users_updates(context), ADAPTER_SIGN_IN, DJANGO_LAST_LOGIN)
        created = User.objects.get(email=GITLAB_EMAIL)
        assert created.avatar == "https://example.com/avatar.png"
        assert created.last_login_medium == "gitlab"
        download.assert_called_once()


@pytest.mark.contract
@pytest.mark.django_db
class TestGodModeMetadataColumns:
    @override_settings(ADMIN_WEBAUTHN_REQUIRED=False)
    def test_admin_password_sign_in_and_sign_out(self, user, setup_instance):
        InstanceAdmin.objects.create(instance=setup_instance, user=user, role=20)
        client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")

        with CaptureQueriesContext(connection) as context:
            _sign_in(client, "/api/instances/admins/sign-in/", user.email)

        updates = _users_updates(context)
        _assert_only(updates, SIGN_IN, DJANGO_LAST_LOGIN)
        assert SIGN_IN in updates

        with CaptureQueriesContext(connection) as context:
            client.post("/api/instances/admins/sign-out/")

        assert _users_updates(context) == [SIGN_OUT]
        user.refresh_from_db()
        assert user.last_login_uagent == "Mozilla/5.0 test"
        assert user.last_logout_time is not None
        assert user.check_password(PASSWORD)

    @override_settings(**WEBAUTHN_SETTINGS)
    def test_admin_security_key_sign_in(self, user, setup_instance):
        InstanceAdmin.objects.create(instance=setup_instance, user=user, role=20)
        client = Client(HTTP_HOST="localhost:8000", HTTP_USER_AGENT="Mozilla/5.0 test")
        _sign_in(client, "/api/instances/admins/sign-in/", user.email)

        with CaptureQueriesContext(connection) as context:
            response = _register(client, SoftwareAuthenticator())

        assert response.status_code == 200, response.content
        updates = _users_updates(context)
        _assert_only(updates, SIGN_IN, DJANGO_LAST_LOGIN)
        assert SIGN_IN in updates
        user.refresh_from_db()
        assert user.last_login_time is not None
        assert user.check_password(PASSWORD)

    def test_first_admin_sign_up(self, setup_instance):
        Instance.objects.filter(pk=setup_instance.pk).update(is_setup_done=False)

        with CaptureQueriesContext(connection) as context:
            response = Client(HTTP_USER_AGENT="Mozilla/5.0 test").post(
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
        updates = _users_updates(context)
        _assert_only(updates, SIGN_IN, DJANGO_LAST_LOGIN)
        assert SIGN_IN in updates
        admin = User.objects.get(email="first-admin@plane.so")
        assert admin.check_password(PASSWORD)
        assert admin.last_login_uagent == "Mozilla/5.0 test"
