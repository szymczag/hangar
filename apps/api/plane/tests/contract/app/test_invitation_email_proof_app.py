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

    def test_a_federated_sign_in_does_when_the_provider_asserts_the_account_email(self):
        invitee = _account()
        FederatedIdentity.objects.create(
            user=invitee, provider="oidc", issuer="https://idp.example", subject="sub-1", email_at_link=INVITEE
        )

        adapter = Adapter(request=RequestFactory().post("/"), provider="oidc")
        adapter.set_user_data({"email": INVITEE, "user": {"is_password_autoset": True}})
        adapter.set_external_identity(
            ExternalIdentity(
                provider="oidc",
                issuer="https://idp.example",
                subject="sub-1",
                subject_format="",
                email=INVITEE,
                email_verified=True,
            )
        )
        adapter.complete_login_or_signup()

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
        _invite(workspace)

        code = _magic_code(INVITEE)
        query = _query(Client().post(reverse("magic-sign-up"), {"email": INVITEE, "code": code}))

        assert "error_code" not in query
        assert User.objects.get(email=INVITEE).is_email_verified is True
