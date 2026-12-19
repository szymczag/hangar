# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The first proof of an account's mailbox ends the access that came before it.

Anyone can sign up with a password for an address they do not own. When the
mailbox owner proves the address for the first time -- a magic code (web app or
Spaces), a GitHub,
GitLab or Gitea sign-in, a federated sign-in, a password reset -- the earlier
password stops working, every session of the account ends and its API tokens
are deactivated. The proving request's own session is created afterwards and
stays. Instance administrators are exempt. A later proof changes nothing.
"""

import time
import uuid
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.test import Client
from django.urls import reverse
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from plane.app.serializers.api import APITokenReadSerializer
from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES
from plane.authentication.utils.account_claim import prove_mailbox
from plane.db.models import APIToken, FederatedIdentity, Session, User
from plane.ext.auth.sessions import mint_app_session
from plane.license.models import InstanceAdmin, InstanceConfiguration
from plane.tests.support.admin_session import authenticate_admin
from plane.tests.contract.app.test_invitation_email_proof_app import (
    INVITEE,
    PASSWORD,
    TestMailboxProofVerifiesTheEmail,
    _account,
    _magic_code,
    _provider_sign_in,
    _query,
    setup_instance,  # noqa: F401 - fixture
)

ME = "/api/users/me/"


def _signed_in(session_key):
    client = Client()
    client.cookies[settings.SESSION_COOKIE_NAME] = session_key
    return client


def _password_sign_in(password=PASSWORD):
    return _query(Client().post(reverse("sign-in"), {"email": INVITEE, "password": password}))


def _magic_sign_in():
    code = _magic_code(INVITEE)
    client = Client()
    assert "error_code" not in _query(client.post(reverse("magic-sign-in"), {"email": INVITEE, "code": code}))
    return client


def _gitlab_sign_in(email):
    """Run the GitLab callback with a canned token and a confirmed profile; no network."""
    for key, value in {
        "IS_GITLAB_ENABLED": "1",
        "GITLAB_CLIENT_ID": "gl-client",
        "GITLAB_CLIENT_SECRET": "gl-secret",
        "GITLAB_HOST": "https://gitlab.example.com",
        "ENABLE_SIGNUP": "1",
    }.items():
        InstanceConfiguration.objects.update_or_create(
            key=key, defaults={"value": value, "category": "GITLAB", "is_encrypted": False}
        )
    client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")
    session = client.session
    session["gitlab_oauth_transaction_app"] = {
        "state": "expected-state",
        "host": "http://localhost",
        "next_path": None,
        "created_at": time.time(),
    }
    session.save()
    module = "plane.authentication.provider.oauth.gitlab.GitLabOAuthProvider"
    profile = {"id": 4242, "email": email, "confirmed_at": "2026-01-01T00:00:00Z", "name": "Invitee"}
    with (
        patch(f"{module}.get_user_token", return_value={"access_token": "access"}),
        patch(f"{module}.get_user_response", return_value=profile),
    ):
        response = client.get("/auth/gitlab/callback/", {"code": "oauth-code", "state": "expected-state"})
    assert "error_code" not in _query(response), response["Location"]
    return client


def _assert_earlier_access_ended(user, earlier_session, token):
    assert not Session.objects.filter(session_key=earlier_session).exists()
    assert _signed_in(earlier_session).get(ME).status_code in (401, 403)
    token.refresh_from_db()
    assert token.is_active is False
    assert APITokenReadSerializer(token).data["is_active"] is False
    user.refresh_from_db()
    assert user.is_email_verified is True


@pytest.mark.contract
@pytest.mark.django_db
class TestFirstProofEndsEarlierAccess:
    def test_a_magic_code_sign_in(self, setup_instance):  # noqa: F811
        squatter = _account()
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)
        assert _signed_in(earlier_session).get(ME).status_code == 200

        owner = _magic_sign_in()

        _assert_earlier_access_ended(squatter, earlier_session, token)
        assert _password_sign_in()["error_code"] == [str(AUTHENTICATION_ERROR_CODES["AUTHENTICATION_FAILED_SIGN_IN"])]
        # The proving sign-in keeps its own session, and the owner may now choose a password.
        assert owner.get(ME).status_code == 200
        squatter.refresh_from_db()
        assert squatter.is_password_autoset is True

    @pytest.mark.parametrize("provider", ["github", "gitea"])
    def test_a_provider_sign_in(self, setup_instance, provider):  # noqa: F811
        squatter = _account()
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)

        owner = _provider_sign_in(provider, INVITEE)

        _assert_earlier_access_ended(squatter, earlier_session, token)
        assert "error_code" in _password_sign_in()
        assert owner.get(ME).status_code == 200

    def test_a_gitlab_sign_in(self, setup_instance):  # noqa: F811
        squatter = _account()
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)

        owner = _gitlab_sign_in(INVITEE)

        _assert_earlier_access_ended(squatter, earlier_session, token)
        assert "error_code" in _password_sign_in()
        assert owner.get(ME).status_code == 200

    def test_a_spaces_magic_code_sign_in(self, setup_instance):  # noqa: F811
        squatter = _account()
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)

        code = _magic_code(INVITEE)
        response = Client().post(reverse("space-magic-sign-in"), {"email": INVITEE, "code": code})

        assert "error_code" not in _query(response)
        _assert_earlier_access_ended(squatter, earlier_session, token)
        assert "error_code" in _password_sign_in()

    def test_a_federated_sign_in(self, setup_instance):  # noqa: F811
        squatter = _account()
        FederatedIdentity.objects.create(
            user=squatter, provider="oidc", issuer="https://idp.example", subject="sub-1", email_at_link=INVITEE
        )
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)

        TestMailboxProofVerifiesTheEmail._federated_sign_in("oidc", "https://idp.example", INVITEE)

        _assert_earlier_access_ended(squatter, earlier_session, token)
        squatter.refresh_from_db()
        assert not squatter.check_password(PASSWORD)

    @pytest.mark.parametrize(
        "url", ["/auth/reset-password/{uidb64}/{token}/", "/auth/spaces/reset-password/{uidb64}/{token}/"]
    )
    def test_a_password_reset(self, url):
        squatter = _account()
        earlier_session = mint_app_session(squatter)
        token = APIToken.objects.create(user=squatter)
        reset_token = PasswordResetTokenGenerator().make_token(squatter)
        uidb64 = urlsafe_base64_encode(smart_bytes(squatter.id))

        new_password = "N3w-and-quite-long-pass!"
        response = Client().post(url.format(uidb64=uidb64, token=reset_token), {"password": new_password})

        assert "error_code" not in _query(response)
        _assert_earlier_access_ended(squatter, earlier_session, token)
        squatter.refresh_from_db()
        assert squatter.check_password(new_password)


@pytest.mark.contract
@pytest.mark.django_db
class TestNothingEndsWithoutAFirstProof:
    def test_a_verified_account_keeps_its_password_sessions_and_tokens(self, setup_instance):  # noqa: F811
        user = _account(verified=True)
        earlier_session = mint_app_session(user)
        token = APIToken.objects.create(user=user)

        _magic_sign_in()

        assert Session.objects.filter(session_key=earlier_session).exists()
        token.refresh_from_db()
        assert token.is_active is True
        assert "error_code" not in _password_sign_in()

    def test_an_instance_admin_is_exempt(self, setup_instance):  # noqa: F811
        admin = _account()
        InstanceAdmin.objects.create(instance=setup_instance, user=admin, role=20)
        earlier_session = mint_app_session(admin)
        token = APIToken.objects.create(user=admin)

        _magic_sign_in()

        assert Session.objects.filter(session_key=earlier_session).exists()
        token.refresh_from_db()
        assert token.is_active is True
        admin.refresh_from_db()
        assert admin.is_email_verified is True
        assert admin.check_password(PASSWORD)

    def test_a_password_sign_in_proves_nothing(self, setup_instance):  # noqa: F811
        user = _account()
        earlier_session = mint_app_session(user)

        assert "error_code" not in _password_sign_in()

        assert Session.objects.filter(session_key=earlier_session).exists()
        user.refresh_from_db()
        assert user.is_email_verified is False

    def test_a_reset_keeps_an_instance_admins_sessions_and_tokens(self, setup_instance):  # noqa: F811
        admin = _account()
        InstanceAdmin.objects.create(instance=setup_instance, user=admin, role=20)
        earlier_session = mint_app_session(admin)
        token = APIToken.objects.create(user=admin)
        reset_token = PasswordResetTokenGenerator().make_token(admin)
        uidb64 = urlsafe_base64_encode(smart_bytes(admin.id))

        new_password = "N3w-and-quite-long-pass!"
        response = Client().post(f"/auth/reset-password/{uidb64}/{reset_token}/", {"password": new_password})

        assert "error_code" not in _query(response)
        assert Session.objects.filter(session_key=earlier_session).exists()
        token.refresh_from_db()
        assert token.is_active is True
        admin.refresh_from_db()
        assert admin.is_email_verified is True
        assert admin.check_password(new_password)


@pytest.mark.contract
@pytest.mark.django_db
class TestAProofIsAllOrNothing:
    def test_a_failed_cleanup_leaves_the_account_unverified(self, setup_instance):  # noqa: F811
        user = _account()
        earlier_session = mint_app_session(user)
        token = APIToken.objects.create(user=user)

        with (
            patch("plane.authentication.utils.account_claim.end_unverified_access", side_effect=RuntimeError),
            pytest.raises(RuntimeError),
        ):
            prove_mailbox(User.objects.get(pk=user.pk), rotate_password=True)

        user.refresh_from_db()
        assert user.is_email_verified is False
        assert user.check_password(PASSWORD)
        assert Session.objects.filter(session_key=earlier_session).exists()

        # The next proof does the cleanup.
        prove_mailbox(user, rotate_password=True)

        _assert_earlier_access_ended(user, earlier_session, token)

    def test_a_profile_save_from_an_earlier_read_does_not_undo_the_proof(self, setup_instance):  # noqa: F811
        user = _account()
        read_before_the_proof = User.objects.get(pk=user.pk)
        prove_mailbox(user, rotate_password=True)
        client = APIClient()
        client.force_authenticate(user=read_before_the_proof)

        response = client.patch(ME, {"first_name": "Renamed"}, format="json")

        assert response.status_code == 200
        user.refresh_from_db()
        assert user.first_name == "Renamed"
        assert user.is_email_verified is True
        assert user.is_password_autoset is True
        assert not user.check_password(PASSWORD)


@pytest.mark.contract
@pytest.mark.django_db
class TestInstanceAdminPromotion:
    URL = "/api/instances/admins/"

    @staticmethod
    def _admin_client(instance):
        admin = User.objects.create(email="admin@ops.example", username=uuid.uuid4().hex, is_email_verified=True)
        InstanceAdmin.objects.create(instance=instance, user=admin, role=20)
        client = APIClient()
        authenticate_admin(client, admin)
        return client

    def test_an_unverified_account_is_not_promoted(self, setup_instance):  # noqa: F811
        user = _account()

        response = self._admin_client(setup_instance).post(self.URL, {"email": INVITEE}, format="json")

        assert response.status_code == 400
        assert "not verified" in response.json()["error"]
        assert not InstanceAdmin.objects.filter(user=user).exists()

    def test_a_verified_account_is_promoted(self, setup_instance):  # noqa: F811
        user = _account(verified=True)

        response = self._admin_client(setup_instance).post(self.URL, {"email": INVITEE}, format="json")

        assert response.status_code == 201
        assert InstanceAdmin.objects.filter(user=user).exists()
