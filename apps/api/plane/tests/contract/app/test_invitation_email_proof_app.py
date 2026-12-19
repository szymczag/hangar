# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Claiming an invitation needs proof of the invited address.

The proof is either a verified email on the account, or the token from the
invitation email. An account's email is verified where control of the mailbox
is shown: a magic-code or provider sign-in, a completed password reset and a
confirmed email change. A password says nothing about the address, so an
account created with one is not verified, and accepts with the emailed link.

With sign up disabled, only an invitee may sign up. A password sign-up must
then carry the invitation's token, which the invite link brings to the form as
next_path.
"""

import json
import time
import uuid
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APIClient

from plane.authentication.adapter.base import Adapter
from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES
from plane.authentication.services.federated_auth import ExternalIdentity
from plane.authentication.utils.workspace_project_join import process_workspace_project_invitations
from plane.db.models import (
    FederatedIdentity,
    Profile,
    Project,
    ProjectMemberInvite,
    User,
    WorkspaceMember,
    WorkspaceMemberInvite,
)
from plane.license.models import InstanceConfiguration
from plane.settings.redis import redis_instance
from plane.tests.contract.app import test_google_auth as _google_auth

setup_instance = _google_auth.setup_instance

INVITEE = "invitee@example.com"
PASSWORD = "Tr0ub4dor&3-quite-long-pass"
USER_LIST_URL = "/api/users/me/workspaces/invitations/"


def _account(email=INVITEE, verified=False):
    user = User.objects.create(email=email, username=uuid.uuid4().hex, is_email_verified=verified)
    user.set_password(PASSWORD)
    user.save()
    Profile.objects.get_or_create(user=user)
    return user


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _invite(workspace, email=INVITEE, **fields):
    defaults = {"token": uuid.uuid4().hex, "role": 15, "expires_at": timezone.now() + timedelta(days=7)}
    defaults.update(fields)
    return WorkspaceMemberInvite.objects.create(workspace=workspace, email=email, **defaults)


def _invite_link(invite):
    query = urlencode({"invitation_id": str(invite.id), "slug": invite.workspace.slug, "token": invite.token})
    return f"/workspace-invitations/?{query}"


def _is_member(user, workspace):
    return WorkspaceMember.objects.filter(workspace=workspace, member=user, is_active=True).exists()


def _query(response):
    assert response.status_code == 302, response
    return parse_qs(urlsplit(response["Location"]).query)


def _disable_signup():
    InstanceConfiguration.objects.update_or_create(
        key="ENABLE_SIGNUP", defaults={"value": "0", "category": "AUTHENTICATION", "is_encrypted": False}
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestWorkspaceInvitationsNeedProof:
    def test_an_unverified_account_lists_no_invitations(self, workspace):
        _invite(workspace)
        response = _client(_account()).get(USER_LIST_URL)

        assert response.status_code == status.HTTP_200_OK
        assert response.data == []

    def test_an_unverified_account_cannot_accept_without_the_token(self, workspace):
        invitee = _account()
        invite = _invite(workspace)

        response = _client(invitee).post(USER_LIST_URL, {"invitations": [str(invite.id)]}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not _is_member(invitee, workspace)
        invite.refresh_from_db()
        assert invite.accepted is False and invite.consumed_at is None

    def test_an_unverified_account_accepts_with_the_token(self, workspace):
        invitee = _account()
        invite = _invite(workspace)

        response = _client(invitee).post(
            f"/api/workspaces/{workspace.slug}/invitations/{invite.id}/join/",
            {"accepted": True, "token": invite.token},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        assert _is_member(invitee, workspace)
        # Accepting with the token proves this invitation, not the account's email.
        invitee.refresh_from_db()
        assert invitee.is_email_verified is False

    # The body is written as JSON text: a lone surrogate is a valid JSON escape
    # but cannot be encoded as UTF-8, so the client could not send it otherwise.
    @pytest.mark.parametrize("token", ["t\\u00f6ken", "\\ud800"], ids=["non-ascii", "lone-surrogate"])
    def test_a_token_that_is_not_ascii_is_refused_not_an_error(self, workspace, token):
        invitee = _account()
        invite = _invite(workspace)

        response = _client(invitee).post(
            f"/api/workspaces/{workspace.slug}/invitations/{invite.id}/join/",
            '{"accepted": true, "token": "%s"}' % token,
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not _is_member(invitee, workspace)

    def test_a_verified_account_lists_without_the_token_and_accepts(self, workspace):
        invitee = _account(verified=True)
        invite = _invite(workspace)
        client = _client(invitee)

        listed = client.get(USER_LIST_URL)
        assert listed.status_code == status.HTTP_200_OK
        assert [str(row["id"]) for row in listed.data] == [str(invite.id)]
        assert "token" not in listed.data[0] and "invite_link" not in listed.data[0]
        assert listed.data[0]["workspace"]["slug"] == workspace.slug

        response = client.post(USER_LIST_URL, {"invitations": [str(invite.id)]}, format="json")
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert _is_member(invitee, workspace)


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectInvitationsNeedProof:
    def test_project_invitations_are_not_listed_to_the_invitee(self, workspace, create_user):
        project = Project.objects.create(name="Proof", identifier="PRF", workspace=workspace, created_by=create_user)
        ProjectMemberInvite.objects.create(
            project=project, workspace=workspace, email=INVITEE, token=uuid.uuid4().hex, role=15
        )
        invitee = _account(verified=True)
        WorkspaceMember.objects.create(workspace=workspace, member=invitee, role=15)

        response = _client(invitee).get(f"/api/users/me/workspaces/{workspace.slug}/projects/invitations/")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


@pytest.mark.contract
@pytest.mark.django_db
class TestAcceptedInvitationsAtSignIn:
    def _accepted(self, workspace):
        return _invite(workspace, accepted=True, responded_at=timezone.now())

    def test_are_not_applied_to_an_unverified_account(self, workspace):
        invitee = _account()
        invite = self._accepted(workspace)

        process_workspace_project_invitations(invitee)

        assert not _is_member(invitee, workspace)
        invite.refresh_from_db()
        assert invite.consumed_at is None

    def test_are_applied_to_a_verified_account(self, workspace):
        invitee = _account(verified=True)
        self._accepted(workspace)

        process_workspace_project_invitations(invitee)

        assert _is_member(invitee, workspace)


def _magic_code(email):
    ri = redis_instance()
    ri.delete(f"magic_{email}")
    ri.delete(f"magic_{email}:issued")
    with patch("plane.bgtasks.magic_link_code_task.magic_link.delay"):
        response = APIClient().post(reverse("magic-generate"), {"email": email}, format="json")
    assert response.status_code == status.HTTP_200_OK
    return json.loads(ri.get(f"magic_{email}"))["token"]


PROVIDERS = {
    "github": {
        "module": "plane.authentication.provider.oauth.github.GitHubOAuthProvider",
        "email": "_GitHubOAuthProvider__get_email",
        "transaction": "github_oauth_transaction_app",
        "config": {"IS_GITHUB_ENABLED": "1", "GITHUB_CLIENT_ID": "gh-client", "GITHUB_CLIENT_SECRET": "gh-secret"},
    },
    "gitea": {
        "module": "plane.authentication.provider.oauth.gitea.GiteaOAuthProvider",
        "email": "_GiteaOAuthProvider__get_email",
        "transaction": "gitea_oauth_transaction_app",
        "config": {
            "IS_GITEA_ENABLED": "1",
            "GITEA_CLIENT_ID": "gitea-client",
            "GITEA_CLIENT_SECRET": "gitea-secret",
            "GITEA_HOST": "https://gitea.example.com",
        },
    },
}


def _provider_sign_in(provider, email):
    """Run a provider's callback with a canned token, profile and verified email; no network."""
    spec = PROVIDERS[provider]
    for key, value in {**spec["config"], "ENABLE_SIGNUP": "1"}.items():
        InstanceConfiguration.objects.update_or_create(
            key=key, defaults={"value": value, "category": provider.upper(), "is_encrypted": False}
        )
    client = Client(HTTP_USER_AGENT="Mozilla/5.0 test")
    session = client.session
    session[spec["transaction"]] = {
        "state": "expected-state",
        "host": "http://localhost",
        "next_path": None,
        "created_at": time.time(),
    }
    session.save()
    with (
        patch(f"{spec['module']}.get_user_token", return_value={"access_token": "access"}),
        patch(f"{spec['module']}.get_user_response", return_value={"id": 4242, "login": "invitee"}),
        patch(f"{spec['module']}.{spec['email']}", return_value=email),
    ):
        response = client.get(f"/auth/{provider}/callback/", {"code": "oauth-code", "state": "expected-state"})
    assert "error_code" not in _query(response), response["Location"]
    return client


@pytest.mark.contract
@pytest.mark.django_db
class TestMailboxProofVerifiesTheEmail:
    def test_a_password_sign_in_does_not(self, setup_instance):
        invitee = _account()
        response = Client().post(reverse("sign-in"), {"email": INVITEE, "password": PASSWORD})

        assert "error_code" not in _query(response)
        invitee.refresh_from_db()
        assert invitee.is_email_verified is False

    def test_a_magic_code_sign_in_does_and_returns_to_the_invite_link(self, setup_instance, workspace):
        invitee = _account()
        invitee.is_password_autoset = True
        invitee.save(update_fields=["is_password_autoset"])
        Profile.objects.filter(user=invitee).update(is_onboarded=True)
        link = _invite_link(_invite(workspace))

        code = _magic_code(INVITEE)
        response = Client().post(reverse("magic-sign-in"), {"email": INVITEE, "code": code, "next_path": link})

        query = _query(response)
        assert "error_code" not in query
        # The link comes back whole, as one value, token included.
        assert query["next_path"] == [link]
        invitee.refresh_from_db()
        assert invitee.is_email_verified is True

    def test_a_magic_code_sign_in_applies_accepted_invitations(self, setup_instance, workspace):
        invitee = _account()
        _invite(workspace, accepted=True, responded_at=timezone.now())

        code = _magic_code(INVITEE)
        Client().post(reverse("magic-sign-in"), {"email": INVITEE, "code": code})

        assert _is_member(invitee, workspace)

    @pytest.mark.parametrize(
        "url", ["/auth/reset-password/{uidb64}/{token}/", "/auth/spaces/reset-password/{uidb64}/{token}/"]
    )
    def test_a_completed_password_reset_does(self, url):
        invitee = _account()
        token = PasswordResetTokenGenerator().make_token(invitee)
        uidb64 = urlsafe_base64_encode(smart_bytes(invitee.id))

        response = Client().post(url.format(uidb64=uidb64, token=token), {"password": "N3w-and-quite-long-pass!"})

        assert "error_code" not in _query(response)
        invitee.refresh_from_db()
        assert invitee.is_email_verified is True

    @staticmethod
    def _federated_sign_in(provider, issuer, asserted_email):
        adapter = Adapter(request=RequestFactory().post("/"), provider=provider)
        adapter.set_user_data({"email": asserted_email, "user": {"is_password_autoset": True}})
        adapter.set_external_identity(
            ExternalIdentity(
                provider=provider,
                issuer=issuer,
                subject="sub-1",
                subject_format="",
                email=asserted_email,
                email_verified=True,
            )
        )
        return adapter.complete_login_or_signup()

    @pytest.mark.parametrize(
        "provider,issuer", [("oidc", "https://idp.example"), ("google", "https://accounts.google.com")]
    )
    def test_a_federated_sign_in_does_when_the_provider_asserts_the_account_email(self, provider, issuer):
        invitee = _account()
        FederatedIdentity.objects.create(
            user=invitee, provider=provider, issuer=issuer, subject="sub-1", email_at_link=INVITEE
        )

        assert self._federated_sign_in(provider, issuer, INVITEE) == invitee

        invitee.refresh_from_db()
        assert invitee.is_email_verified is True

    @pytest.mark.parametrize(
        "provider,issuer", [("oidc", "https://idp.example"), ("google", "https://accounts.google.com")]
    )
    def test_a_federated_sign_in_does_not_when_the_asserted_email_differs(self, provider, issuer):
        invitee = _account()
        FederatedIdentity.objects.create(
            user=invitee, provider=provider, issuer=issuer, subject="sub-1", email_at_link=INVITEE
        )

        # The identity is bound to this account, but the provider now vouches
        # for another address, which says nothing about the account's own.
        assert self._federated_sign_in(provider, issuer, "renamed@example.com") == invitee

        invitee.refresh_from_db()
        assert invitee.is_email_verified is False
        assert invitee.email == INVITEE

    @pytest.mark.parametrize("provider", ["github", "gitea"])
    def test_a_github_or_gitea_sign_in_of_an_existing_account_does(self, provider, setup_instance):
        invitee = _account()
        _provider_sign_in(provider, INVITEE)

        invitee.refresh_from_db()
        assert invitee.is_email_verified is True


@pytest.mark.contract
@pytest.mark.django_db
class TestClosedSignUpNeedsProof:
    def _sign_up(self, next_path=None):
        data = {"email": INVITEE, "password": PASSWORD}
        if next_path:
            data["next_path"] = next_path
        return Client().post(reverse("sign-up"), data)

    def test_a_password_sign_up_without_the_token_is_refused(self, setup_instance, workspace):
        _disable_signup()
        _invite(workspace)

        query = _query(self._sign_up())

        assert query["error_code"] == [str(AUTHENTICATION_ERROR_CODES["SIGNUP_DISABLED"])]
        assert not User.objects.filter(email=INVITEE).exists()

    def test_a_password_sign_up_with_another_invitations_token_is_refused(self, setup_instance, workspace):
        _disable_signup()
        _invite(workspace)
        other = _invite(workspace, email="someone-else@example.com")

        query = _query(self._sign_up(_invite_link(other)))

        assert query["error_code"] == [str(AUTHENTICATION_ERROR_CODES["SIGNUP_DISABLED"])]
        assert not User.objects.filter(email=INVITEE).exists()

    def test_a_password_sign_up_with_the_token_succeeds_and_keeps_the_link(self, setup_instance, workspace):
        _disable_signup()
        invite = _invite(workspace)
        link = _invite_link(invite)

        query = _query(self._sign_up(link))

        assert "error_code" not in query
        assert query["next_path"] == [link]
        user = User.objects.get(email=INVITEE)
        assert user.is_email_verified is False
        # The invitation has authorized its one sign-up.
        invite.refresh_from_db()
        assert invite.signup_authorized_at is not None
        # The new account then accepts with the token from the link.
        response = _client(user).post(
            f"/api/workspaces/{workspace.slug}/invitations/{invite.id}/join/",
            {"accepted": True, "token": invite.token},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert _is_member(user, workspace)

    def test_a_magic_code_sign_up_proves_the_address(self, setup_instance, workspace):
        _disable_signup()
        invite = _invite(workspace)

        code = _magic_code(INVITEE)
        query = _query(Client().post(reverse("magic-sign-up"), {"email": INVITEE, "code": code}))

        assert "error_code" not in query
        assert User.objects.get(email=INVITEE).is_email_verified is True
        invite.refresh_from_db()
        assert invite.signup_authorized_at is not None

    @pytest.mark.parametrize(
        "state",
        [
            {"expires_at": timezone.now() - timedelta(seconds=1)},
            {"accepted": True, "responded_at": timezone.now()},
        ],
        ids=["expired", "accepted"],
    )
    def test_a_password_sign_up_with_an_inactive_invitations_token_is_refused(self, setup_instance, workspace, state):
        _disable_signup()
        invite = _invite(workspace, **state)

        query = _query(self._sign_up(_invite_link(invite)))

        assert query["error_code"] == [str(AUTHENTICATION_ERROR_CODES["SIGNUP_DISABLED"])]
        assert not User.objects.filter(email=INVITEE).exists()

    def test_a_password_sign_up_with_a_non_ascii_token_is_refused_not_an_error(self, setup_instance, workspace):
        _disable_signup()
        _invite(workspace)
        link = "/workspace-invitations/?" + urlencode({"token": "t\u00f6ken"})

        query = _query(self._sign_up(link))

        assert query["error_code"] == [str(AUTHENTICATION_ERROR_CODES["SIGNUP_DISABLED"])]
        assert not User.objects.filter(email=INVITEE).exists()
