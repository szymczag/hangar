# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Inviting again, sending an invitation again, and what an invitation is worth.

An invitation is pending until it is answered, withdrawn or seven days old.
Only a pending one keeps its address from being invited again, is offered to
its recipient, or decides the role somebody joins with.
"""

import threading
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.authentication.utils.redirection_path import get_redirection_path
from plane.authentication.utils.sso_auto_join import auto_join_projects, auto_join_workspaces
from plane.bgtasks import workspace_invitation_task
from plane.db.models import (
    EmailOutbox,
    Profile,
    Project,
    ProjectMember,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceMemberInvite,
)
from plane.license.models import InstanceConfiguration

ADMIN, MEMBER, GUEST = 20, 15, 5
INVITEE = "invitee@corp.com"
SEND = "plane.app.views.workspace.invite.workspace_invitation.delay"

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _fresh_throttles():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def send():
    with patch(SEND) as delay:
        yield delay


def _store(key, value):
    InstanceConfiguration.objects.update_or_create(
        key=key, defaults={"value": value, "category": "TEST", "is_encrypted": False}
    )


def _person(email=INVITEE, **values):
    user = User.objects.create(email=email, username=uuid.uuid4().hex, **values)
    Profile.objects.get_or_create(user=user)
    return user


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _invite(workspace, email=INVITEE, sender=None, *, age=timedelta(days=1), **values):
    """An invitation sent ``age`` ago."""
    return WorkspaceMemberInvite.objects.bulk_create(
        [
            WorkspaceMemberInvite(
                **{
                    "workspace": workspace,
                    "email": email,
                    "role": MEMBER,
                    "token": uuid.uuid4().hex,
                    "created_by": sender,
                    "expires_at": timezone.now() - age + timedelta(days=7),
                    **values,
                }
            )
        ]
    )[0]


EXPIRED = {"age": timedelta(days=30)}


def _declined():
    now = timezone.now()
    return {"responded_at": now, "revoked_at": now}


def _create(client, workspace, *entries):
    return client.post(f"/api/workspaces/{workspace.slug}/invitations/", {"emails": list(entries)}, format="json")


def _resend(client, invite):
    return client.post(f"/api/workspaces/{invite.workspace.slug}/invitations/{invite.id}/resend/")


def _join(user, invite, token=None):
    return _client(user).post(
        f"/api/workspaces/{invite.workspace.slug}/invitations/{invite.id}/join/",
        {"token": token or invite.token, "accepted": True},
        format="json",
    )


class TestInvitingAgain:
    @pytest.mark.parametrize("state", ["expired", "declined", "never dated"])
    def test_a_finished_invitation_is_replaced_and_mailed(self, session_client, workspace, send, state):
        values = {"expired": EXPIRED, "declined": _declined(), "never dated": {"expires_at": None}}[state]
        old = _invite(workspace, **values)

        response = _create(session_client, workspace, {"email": INVITEE, "role": GUEST})

        assert response.status_code == status.HTTP_200_OK
        new = WorkspaceMemberInvite.objects.get(workspace=workspace, email=INVITEE)
        assert new.id != old.id
        assert new.role == GUEST
        assert new.expires_at > timezone.now()
        # What is mailed is the invitation that exists.
        send.assert_called_once()
        assert send.call_args.args[2] == new.token

    def test_a_pending_invitation_is_reported_and_nothing_is_sent(self, session_client, workspace, send):
        waiting = _invite(workspace)

        response = _create(
            session_client,
            workspace,
            {"email": "Invitee@Corp.com", "role": MEMBER},
            {"email": "other@corp.com", "role": MEMBER},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["emails"] == [INVITEE]
        send.assert_not_called()
        assert list(WorkspaceMemberInvite.objects.filter(workspace=workspace)) == [waiting]

    def test_addresses_are_written_in_one_order(self, session_client, workspace, send):
        """Two overlapping requests that insert in opposite orders wait for each other."""
        _create(session_client, workspace, {"email": "b@corp.com"}, {"email": "a@corp.com"})

        assert [call.args[0] for call in send.call_args_list] == ["a@corp.com", "b@corp.com"]

    def test_the_same_address_twice_is_refused(self, session_client, workspace, send):
        response = _create(
            session_client, workspace, {"email": INVITEE, "role": MEMBER}, {"email": "INVITEE@corp.com", "role": GUEST}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not WorkspaceMemberInvite.objects.exists()

    def test_a_member_is_recognised_whatever_the_case(self, session_client, workspace, send):
        WorkspaceMember.objects.create(workspace=workspace, member=_person(), role=MEMBER)

        response = _create(session_client, workspace, {"email": "INVITEE@corp.com", "role": GUEST})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not WorkspaceMemberInvite.objects.exists()

    def test_an_invitation_to_another_workspace_does_not_count(self, session_client, workspace, create_user, send):
        elsewhere = Workspace.objects.create(name="Other", slug="other", owner=create_user)
        _invite(elsewhere)

        assert _create(session_client, workspace, {"email": INVITEE}).status_code == status.HTTP_200_OK

    def test_a_long_address_gets_a_token_that_fits(self, session_client, workspace, send):
        email = f"{'a' * 60}@{'b' * 60}.{'c' * 60}.com"

        assert _create(session_client, workspace, {"email": email}).status_code == status.HTTP_200_OK


class TestResending:
    @pytest.mark.parametrize("age", [timedelta(days=1), timedelta(days=30)])
    def test_it_renews_the_invitation_and_mails_the_new_link(self, session_client, workspace, send, age):
        invite = _invite(workspace, age=age, signup_authorized_at=timezone.now())
        old_token = invite.token

        response = _resend(session_client, invite)

        assert response.status_code == status.HTTP_200_OK
        invite.refresh_from_db()
        assert invite.token != old_token
        assert invite.expires_at > timezone.now() + timedelta(days=6)
        assert invite.signup_authorized_at is None
        assert response.json()["id"] == str(invite.id)
        assert invite.token in response.json()["invite_link"]
        send.assert_called_once()
        assert send.call_args.args[2] == invite.token
        user = _person()
        assert _join(user, invite, token=old_token).status_code == status.HTTP_403_FORBIDDEN
        assert _join(user, invite).status_code == status.HTTP_200_OK

    def test_twice_in_a_row_is_refused(self, session_client, workspace, send):
        invite = _invite(workspace)

        assert _resend(session_client, invite).status_code == status.HTTP_200_OK
        assert _resend(session_client, invite).status_code == status.HTTP_429_TOO_MANY_REQUESTS
        send.assert_called_once()

    def test_one_person_has_an_hourly_budget(self, session_client, workspace, send):
        from plane.app.views.workspace.invite import InvitationResendThrottle

        with patch.object(InvitationResendThrottle, "rate", "1/hour"):
            assert _resend(session_client, _invite(workspace)).status_code == status.HTTP_200_OK
            other = _invite(workspace, email="other@corp.com")
            refused = _resend(session_client, other)
            assert refused.status_code == status.HTTP_429_TOO_MANY_REQUESTS
            assert "too many invitations" in refused.json()["error"]

    def test_a_declined_invitation_is_not_sent_again(self, session_client, workspace, send):
        assert _resend(session_client, _invite(workspace, **_declined())).status_code == status.HTTP_409_CONFLICT
        send.assert_not_called()

    def test_an_accepted_or_withdrawn_one_is_gone(self, session_client, workspace, send):
        invite = _invite(workspace, consumed_at=timezone.now(), deleted_at=timezone.now())
        assert _resend(session_client, invite).status_code == status.HTTP_404_NOT_FOUND

    def test_somebody_who_joined_meanwhile_is_not_invited(self, session_client, workspace, send):
        invite = _invite(workspace)
        WorkspaceMember.objects.create(workspace=workspace, member=_person(), role=MEMBER)

        assert _resend(session_client, invite).status_code == status.HTTP_400_BAD_REQUEST
        send.assert_not_called()

    def test_the_domain_policy_is_asked_again(self, session_client, workspace, send):
        invite = _invite(workspace, email="outsider@example.org")
        _store("SSO_ENFORCED_DOMAINS", "corp.com=google")
        _store("RESTRICT_INVITES_TO_SSO_DOMAINS", "1")

        assert _resend(session_client, invite).status_code == status.HTTP_400_BAD_REQUEST
        send.assert_not_called()

    def test_a_member_resends_only_their_own_and_up_to_their_role(self, workspace, create_user, send):
        _store("ALLOW_MEMBERS_TO_INVITE", "1")
        member = _person("member@corp.com")
        WorkspaceMember.objects.create(workspace=workspace, member=member, role=MEMBER)
        client = _client(member)

        theirs = _invite(workspace, email="a@corp.com", sender=create_user)
        raised = _invite(workspace, email="b@corp.com", sender=member, role=ADMIN)
        own = _invite(workspace, email="c@corp.com", sender=member)

        assert _resend(client, theirs).status_code == status.HTTP_404_NOT_FOUND
        assert _resend(client, raised).status_code == status.HTTP_400_BAD_REQUEST
        assert _resend(client, own).status_code == status.HTTP_200_OK

        _store("ALLOW_MEMBERS_TO_INVITE", "0")
        assert _resend(client, own).status_code == status.HTTP_403_FORBIDDEN

    def test_nobody_else_may(self, workspace, send):
        invite = _invite(workspace)
        guest = _person("guest@corp.com")
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=GUEST)

        assert _resend(_client(guest), invite).status_code == status.HTTP_403_FORBIDDEN
        assert _resend(_client(_person("stranger@corp.com")), invite).status_code == status.HTTP_403_FORBIDDEN
        assert _resend(APIClient(), invite).status_code in (401, 403)

    def test_durable_delivery_sends_a_second_email(self, session_client, workspace, create_user, settings):
        """The outbox keeps one email per key: a resend needs its own, a retried task does not."""
        settings.EMAIL_DELIVERY_V2_ENABLED = True
        invite = _invite(workspace, sender=create_user)

        def run(*args):
            workspace_invitation_task.workspace_invitation(*args)

        with patch("plane.mailer.service.get_transport") as transport, patch(SEND, side_effect=run) as send:
            transport.return_value.send.return_value.provider_message_id = ""
            run(invite.email, workspace.id, invite.token, "https://hangar.corp.com", create_user.email)
            assert EmailOutbox.objects.filter(recipient_email=INVITEE).count() == 1

            assert _resend(session_client, invite).status_code == status.HTTP_200_OK
            assert EmailOutbox.objects.filter(recipient_email=INVITEE).count() == 2

            run(*send.call_args.args)
            assert EmailOutbox.objects.filter(recipient_email=INVITEE).count() == 2


class TestTheRoleSomebodyJoinsWith:
    @pytest.fixture(autouse=True)
    def _auto_join(self, workspace):
        _store("SSO_ENFORCED_DOMAINS", "corp.com=google")
        _store("SSO_AUTO_JOIN_WORKSPACES", f"corp.com={workspace.slug}:member")

    def _role(self, user, workspace):
        return WorkspaceMember.objects.get(workspace=workspace, member=user).role

    @pytest.mark.parametrize("role", [GUEST, MEMBER, ADMIN])
    def test_a_pending_invitation_decides(self, workspace, role):
        _invite(workspace, sender=workspace.owner, role=role)
        user = _person(is_email_verified=True)

        auto_join_workspaces(user=user)

        assert self._role(user, workspace) == role

    @pytest.mark.parametrize("sender", ["a member", "a former admin", "nobody recorded"])
    def test_only_an_admins_invitation_does(self, workspace, sender):
        inviter = None
        if sender != "nobody recorded":
            inviter = _person("inviter@corp.com")
            role, active = (MEMBER, True) if sender == "a member" else (ADMIN, False)
            WorkspaceMember.objects.create(workspace=workspace, member=inviter, role=role, is_active=active)
        _invite(workspace, sender=inviter, role=GUEST)
        user = _person(is_email_verified=True)

        auto_join_workspaces(user=user)

        assert self._role(user, workspace) == MEMBER

    def test_a_finished_or_foreign_invitation_does_not(self, workspace, create_user):
        elsewhere = Workspace.objects.create(name="Other", slug="other", owner=create_user)
        _invite(workspace, sender=workspace.owner, role=ADMIN, **EXPIRED)
        _invite(elsewhere, sender=workspace.owner, role=ADMIN)
        user = _person(is_email_verified=True)

        auto_join_workspaces(user=user)

        assert self._role(user, workspace) == MEMBER

    @pytest.mark.parametrize("invited, joined", [(ADMIN, MEMBER), (GUEST, GUEST)])
    def test_an_unproved_address_gains_nothing_from_it(self, workspace, invited, joined):
        _invite(workspace, sender=workspace.owner, role=invited)
        user = _person(is_email_verified=False)

        auto_join_workspaces(user=user)

        assert self._role(user, workspace) == joined

    def test_a_workspace_guest_is_a_guest_in_the_projects_too(self, workspace):
        project = Project.objects.create(name="Project", identifier="PRJ", workspace=workspace)
        _store("SSO_AUTO_JOIN_PROJECTS", f"corp.com={workspace.slug}/PRJ:member")
        _invite(workspace, sender=workspace.owner, role=GUEST)
        user = _person(is_email_verified=True)

        auto_join_workspaces(user=user)
        auto_join_projects(user=user)

        assert ProjectMember.objects.get(project=project, member=user).role == GUEST


class TestAccepting:
    @pytest.mark.parametrize("path", ["link", "list"])
    @pytest.mark.parametrize("active, role", [(True, ADMIN), (False, GUEST)])
    def test_only_a_returning_member_takes_the_invited_role(self, workspace, path, active, role):
        user = _person(is_email_verified=True)
        membership = WorkspaceMember.objects.create(workspace=workspace, member=user, role=ADMIN, is_active=active)
        invite = _invite(workspace, role=GUEST)

        if path == "link":
            response = _join(user, invite)
        else:
            response = _client(user).post(
                "/api/users/me/workspaces/invitations/", {"invitations": [str(invite.id)]}, format="json"
            )

        assert response.status_code in (status.HTTP_200_OK, status.HTTP_204_NO_CONTENT)
        membership.refresh_from_db()
        assert (membership.is_active, membership.role) == (True, role)
        assert not WorkspaceMemberInvite.objects.filter(pk=invite.pk).exists()

    def test_only_pending_invitations_are_offered(self, workspace, create_user):
        user = _person(is_email_verified=True)
        others = [Workspace.objects.create(name=slug, slug=slug, owner=create_user) for slug in ("w-one", "w-two")]
        _invite(others[0], **EXPIRED)
        _invite(others[1], **_declined())
        client = _client(user)

        assert client.get("/api/users/me/workspaces/invitations/").json() == []
        assert client.get("/api/users/me/settings/").json()["workspace"]["invites"] == 0
        Profile.objects.filter(user=user).update(is_onboarded=True)
        assert get_redirection_path(user) == "create-workspace"

        pending = _invite(workspace, email="Invitee@Corp.com")
        assert [row["id"] for row in client.get("/api/users/me/workspaces/invitations/").json()] == [str(pending.id)]
        assert get_redirection_path(user) == "invitations"

    def test_the_public_invitation_says_when_it_expires(self, workspace):
        invite = _invite(workspace, **EXPIRED)

        body = APIClient().get(f"/api/workspaces/{workspace.slug}/invitations/{invite.id}/join/").json()

        assert body["expires_at"] is not None


class TestApiInvitations:
    def _post(self, client, workspace, email=INVITEE):
        return client.post(
            f"/api/v1/workspaces/{workspace.slug}/invitations/", {"email": email, "role": MEMBER}, format="json"
        )

    def test_it_can_be_accepted_and_is_mailed(self, api_key_client, workspace, send):
        assert self._post(api_key_client, workspace, "Invitee@Corp.com").status_code == status.HTTP_201_CREATED

        invite = WorkspaceMemberInvite.objects.get(workspace=workspace)
        assert invite.email == INVITEE
        send.assert_called_once()
        assert _join(_person(), invite).status_code == status.HTTP_200_OK

    def test_a_member_is_not_invited(self, api_key_client, workspace, send):
        WorkspaceMember.objects.create(workspace=workspace, member=_person(), role=MEMBER)

        response = self._post(api_key_client, workspace, "Invitee@Corp.com")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not WorkspaceMemberInvite.objects.exists()
        send.assert_not_called()

    def test_somebody_removed_from_the_workspace_can_be_invited(self, api_key_client, workspace, send):
        WorkspaceMember.objects.create(workspace=workspace, member=_person(), role=MEMBER, is_active=False)
        assert self._post(api_key_client, workspace).status_code == status.HTTP_201_CREATED

    def test_only_a_pending_invitation_blocks_another(self, api_key_client, workspace, send):
        _invite(workspace, **EXPIRED)
        assert self._post(api_key_client, workspace).status_code == status.HTTP_201_CREATED
        assert self._post(api_key_client, workspace).status_code == status.HTTP_400_BAD_REQUEST
        send.assert_called_once()


def _in_thread(call, results):
    def run():
        try:
            results.append(call().status_code)
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    thread.start()
    return thread


@pytest.mark.django_db(transaction=True)
class TestAtTheSameTime:
    def test_two_people_inviting_one_address_leave_one_invitation(self, workspace, create_user, send):
        results = []
        threads = [
            _in_thread(lambda: _create(_client(create_user), workspace, {"email": INVITEE}), results) for _ in range(2)
        ]
        for thread in threads:
            thread.join(timeout=20)

        assert results.count(status.HTTP_200_OK) == 1
        assert len(results) == 2 and set(results) <= {200, 400, 409}
        assert WorkspaceMemberInvite.objects.filter(workspace=workspace, email=INVITEE).count() == 1
        send.assert_called_once()

    def test_resending_waits_for_an_acceptance_and_finds_nothing_left(self, workspace, create_user, send):
        invite = _invite(workspace)
        results = []
        with transaction.atomic():
            WorkspaceMemberInvite.objects.select_for_update().get(pk=invite.pk)
            thread = _in_thread(lambda: _resend(_client(create_user), invite), results)
            thread.join(timeout=1)
            assert thread.is_alive()
            now = timezone.now()
            WorkspaceMemberInvite.objects.filter(pk=invite.pk).update(accepted=True, consumed_at=now, deleted_at=now)
        thread.join(timeout=20)

        assert results == [status.HTTP_404_NOT_FOUND]
        assert WorkspaceMemberInvite.all_objects.get(pk=invite.pk).token == invite.token
        send.assert_not_called()
