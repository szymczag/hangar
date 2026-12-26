# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A project invitation from its creation to the membership it grants.

A project admin invites active members of the workspace. An address from outside
it needs the right to invite to the workspace too, when the invitation is created
and again when it is accepted, because accepting adds a workspace membership. The
link in the email opens the invitation page for seven days, and only the email
carries the token.
"""

import re
from datetime import timedelta
from html import unescape
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.project_invitation_task import project_invitation
from plane.db.models import Project, ProjectMember, ProjectMemberInvite, User, WorkspaceMember
from plane.license.models import InstanceConfiguration

ADMIN, MEMBER, GUEST = 20, 15, 5
SITE = "https://hangar.corp.com"


def _allow_members(value):
    InstanceConfiguration.objects.update_or_create(
        key="ALLOW_MEMBERS_TO_INVITE",
        defaults={"value": value, "category": "WORKSPACE_MANAGEMENT", "is_encrypted": False},
    )


@pytest.fixture
def members_may_invite(db):
    _allow_members("1")


@pytest.fixture
def members_may_not_invite(db):
    _allow_members("0")


@pytest.fixture
def project(workspace):
    return Project.objects.create(name="Café & Co", identifier="CAF", workspace=workspace)


def _user(email=None):
    uid = uuid4().hex[:8]
    return User.objects.create(email=email or f"person-{uid}@corp.com", username=f"person_{uid}")


def _member(workspace, role=MEMBER, is_active=True, email=None):
    user = _user(email)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=is_active)
    return user


def _project_admin(project, workspace_role):
    user = _member(project.workspace, role=workspace_role)
    ProjectMember.objects.create(project=project, member=user, role=ADMIN)
    return user


def _client(user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _invites_url(project, pk=None):
    url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/invitations/"
    return f"{url}{pk}/" if pk else url


def _join_url(invite):
    return f"/api/workspaces/{invite.workspace.slug}/projects/{invite.project_id}/join/{invite.id}/"


def _create(user, project, *entries):
    """The response and the number of emails queued."""
    emails = [{"email": email, "role": role} for email, role in entries]
    with patch("plane.app.views.project.invite.project_invitation.delay") as send:
        response = _client(user).post(_invites_url(project), {"emails": emails}, format="json")
    return response, send.call_count


def _invite(project, email, sender, role=MEMBER, age=timedelta(0)):
    invite = ProjectMemberInvite(project=project, email=email, token=uuid4().hex, role=role)
    # BaseModel.save() takes the sender from the request in flight, not from the constructor.
    invite.save(created_by_id=sender.id if sender else None)
    if age:
        ProjectMemberInvite.objects.filter(pk=invite.pk).update(created_at=timezone.now() - age)
        invite.refresh_from_db()
    return invite


def _answer(user, invite, accepted=True, token=None):
    return _client(user).post(
        _join_url(invite), {"token": invite.token if token is None else token, "accepted": accepted}, format="json"
    )


def _send(invite, sender):
    """The arguments the mailer gets when the task runs."""
    with patch("plane.bgtasks.project_invitation_task.enqueue_rendered_email") as enqueue:
        project_invitation(invite.email, invite.project_id, invite.token, SITE, sender.email)
    invite.refresh_from_db()
    return enqueue.call_args.kwargs


@pytest.mark.contract
@pytest.mark.django_db
class TestWhoMayBeInvited:
    def test_a_project_admin_invites_a_workspace_member(self, project, members_may_not_invite):
        member = _member(project.workspace, email="member@corp.com")

        # Addresses are stored in lower case, so they are looked up that way too.
        response, sent = _create(_project_admin(project, MEMBER), project, (" Member@Corp.com ", MEMBER))

        assert response.status_code == status.HTTP_200_OK
        assert sent == 1
        assert ProjectMemberInvite.objects.filter(project=project, email=member.email).exists()

    @pytest.mark.parametrize("outsider", ["no account", "no membership", "deactivated membership"])
    def test_a_project_admin_alone_invites_nobody_else(self, project, members_may_not_invite, outsider):
        email = "outsider@corp.com"
        if outsider == "no membership":
            _user(email)
        elif outsider == "deactivated membership":
            _member(project.workspace, is_active=False, email=email)

        response, sent = _create(_project_admin(project, MEMBER), project, (email, MEMBER))

        # One answer for all three, so it says nothing about the account.
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {
            "error": "You can invite only active members of this workspace. "
            "Inviting anybody else requires permission to invite people to the workspace."
        }
        assert sent == 0
        assert not ProjectMemberInvite.objects.filter(project=project).exists()

    def test_one_outsider_refuses_the_whole_list(self, project, members_may_not_invite):
        member = _member(project.workspace)

        response, sent = _create(
            _project_admin(project, MEMBER), project, (member.email, MEMBER), ("outsider@corp.com", MEMBER)
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert sent == 0
        assert not ProjectMemberInvite.objects.filter(project=project).exists()

    def test_a_workspace_admin_invites_an_outsider(self, project, members_may_not_invite):
        sender = _project_admin(project, ADMIN)

        response, sent = _create(sender, project, ("outsider@corp.com", MEMBER))

        assert response.status_code == status.HTTP_200_OK
        assert sent == 1
        assert ProjectMemberInvite.objects.get(project=project).created_by_id == sender.id

    def test_a_member_invites_an_outsider_where_members_may_invite(self, project, members_may_invite):
        response, sent = _create(_project_admin(project, MEMBER), project, ("outsider@corp.com", MEMBER))

        assert response.status_code == status.HTTP_200_OK
        assert sent == 1

    def test_a_guest_never_invites_an_outsider(self, project, members_may_invite):
        response, sent = _create(_project_admin(project, GUEST), project, ("outsider@corp.com", GUEST))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert sent == 0

    def test_the_guard_on_workspace_roles_ignores_the_case_of_the_address(self, project, members_may_not_invite):
        _member(project.workspace, role=GUEST, email="guest@corp.com")

        response, sent = _create(_project_admin(project, MEMBER), project, ("Guest@corp.com", MEMBER))

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert sent == 0


@pytest.mark.contract
@pytest.mark.django_db
class TestAccepting:
    @pytest.mark.parametrize("role, workspace_role", [(ADMIN, MEMBER), (MEMBER, MEMBER), (GUEST, GUEST)])
    def test_an_outsider_joins_the_workspace_and_the_project(
        self, project, members_may_not_invite, role, workspace_role
    ):
        invitee = _user()
        invite = _invite(project, invitee.email, _project_admin(project, ADMIN), role=role)

        assert _answer(invitee, invite).status_code == status.HTTP_200_OK

        assert WorkspaceMember.objects.get(workspace=project.workspace, member=invitee).role == workspace_role
        assert ProjectMember.objects.get(project=project, member=invitee).role == role

    def test_a_workspace_member_joins_whoever_sent_the_invitation(self, project, members_may_not_invite):
        invitee = _member(project.workspace)
        invite = _invite(project, invitee.email, sender=None)

        assert _answer(invitee, invite).status_code == status.HTTP_200_OK
        assert ProjectMember.objects.filter(project=project, member=invitee, is_active=True).exists()

    @pytest.mark.parametrize("sender", ["unknown", "member", "demoted", "removed", "deactivated account"])
    def test_an_outsider_needs_a_sender_who_may_invite_to_the_workspace(self, project, members_may_not_invite, sender):
        user = None if sender == "unknown" else _project_admin(project, MEMBER if sender == "member" else ADMIN)
        invitee = _user()
        invite = _invite(project, invitee.email, user)
        membership = WorkspaceMember.objects.filter(member=user) if user else None
        if sender == "demoted":
            membership.update(role=MEMBER)
        elif sender == "removed":
            membership.update(is_active=False)
        elif sender == "deactivated account":
            User.objects.filter(pk=user.pk).update(is_active=False)

        response = _answer(invitee, invite)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "sender_cannot_invite"
        assert not WorkspaceMember.objects.filter(workspace=project.workspace, member=invitee).exists()
        assert not ProjectMember.objects.filter(project=project, member=invitee).exists()
        invite.refresh_from_db()
        assert invite.responded_at is None

    def test_turning_the_setting_off_stops_a_members_invitation(self, project, members_may_invite):
        invitee = _user()
        invite = _invite(project, invitee.email, _project_admin(project, MEMBER))
        _allow_members("0")
        assert _answer(invitee, invite).json()["code"] == "sender_cannot_invite"

        _allow_members("1")
        assert _answer(invitee, invite).status_code == status.HTTP_200_OK

    def test_a_refused_invitation_can_still_be_declined(self, project, members_may_not_invite):
        invitee = _user()
        invite = _invite(project, invitee.email, sender=None)

        assert _answer(invitee, invite, accepted=False).status_code == status.HTTP_200_OK
        assert not WorkspaceMember.objects.filter(workspace=project.workspace, member=invitee).exists()

    def test_a_former_member_is_told_what_is_missing(self, project, members_may_not_invite):
        invitee = _member(project.workspace, is_active=False)
        invite = _invite(project, invitee.email, _project_admin(project, ADMIN))

        response = _answer(invitee, invite)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "workspace_invitation_required"
        invite.refresh_from_db()
        assert invite.responded_at is None

    @pytest.mark.parametrize("accepted", [True, False])
    def test_it_works_for_seven_days(self, project, members_may_not_invite, accepted):
        sender = _project_admin(project, ADMIN)
        invitee = _user()
        old = _invite(project, invitee.email, sender, age=timedelta(days=7))
        recent = _invite(project, invitee.email, sender, age=timedelta(days=7) - timedelta(minutes=1))

        response = _answer(invitee, old, accepted=accepted)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"error": "This invitation has expired"}
        old.refresh_from_db()
        assert old.responded_at is None
        assert _answer(invitee, recent, accepted=accepted).status_code == status.HTTP_200_OK

    def test_it_is_answered_once(self, project, members_may_not_invite):
        invitee = _user()
        invite = _invite(project, invitee.email, _project_admin(project, ADMIN))
        assert _answer(invitee, invite, accepted=False).status_code == status.HTTP_200_OK

        assert _answer(invitee, invite).status_code == status.HTTP_400_BAD_REQUEST
        assert not ProjectMember.objects.filter(project=project, member=invitee).exists()

    @pytest.mark.parametrize("token", ["", "wrong", "töken", 5, None, ["x"]])
    def test_the_token_is_required(self, project, members_may_not_invite, token):
        invitee = _user()
        invite = _invite(project, invitee.email, _project_admin(project, ADMIN))

        response = _client(invitee).post(_join_url(invite), {"token": token, "accepted": True}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not ProjectMember.objects.filter(project=project, member=invitee).exists()

    def test_another_account_is_refused(self, project, members_may_not_invite):
        invite = _invite(project, "invitee@corp.com", _project_admin(project, ADMIN))

        assert _answer(_user(), invite).status_code == status.HTTP_403_FORBIDDEN
        assert _answer(None, invite).status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.contract
@pytest.mark.django_db
class TestTheEmail:
    def test_both_parts_carry_the_link(self, project):
        sender = _project_admin(project, ADMIN)
        invite = _invite(project, "invitee+tag@corp.com", sender)
        invite.token = "a+b&c=d/é"
        invite.save(update_fields=["token"])

        mail = _send(invite, sender)

        links = set(re.findall(r'href="([^"]*project-invitations[^"]*)"', mail["html_body"]))
        assert len(links) == 1
        link = unescape(links.pop())
        assert link in mail["text_body"]
        url = urlsplit(link)
        assert f"{url.scheme}://{url.netloc}{url.path}" == f"{SITE}/project-invitations/"
        assert parse_qs(url.query) == {
            "invitation_id": [str(invite.id)],
            "slug": [project.workspace.slug],
            "project_id": [str(project.id)],
            "token": [invite.token],
        }
        assert "invitee" not in link

    def test_the_token_is_random(self, project):
        _create(_project_admin(project, ADMIN), project, ("invitee@corp.com", MEMBER))

        assert re.fullmatch(r"[\w-]{43}", ProjectMemberInvite.objects.get(project=project).token)

    def test_sending_keeps_the_sender(self, project):
        """The sender decides later whether the invitation may add somebody to the workspace."""
        sender = _project_admin(project, ADMIN)
        invite = _invite(project, "invitee@corp.com", sender)

        _send(invite, sender)

        assert invite.created_by_id == sender.id


@pytest.mark.contract
@pytest.mark.django_db
class TestWhatTheApiShows:
    def test_no_response_contains_the_token(self, project, members_may_not_invite):
        sender = _project_admin(project, ADMIN)
        invitee = _user()
        created, _ = _create(sender, project, (invitee.email, MEMBER))
        invite = ProjectMemberInvite.objects.get(project=project)
        _send(invite, sender)
        assert invite.token in invite.message  # otherwise this test proves nothing

        responses = [
            created,
            _client(sender).get(_invites_url(project)),
            _client(sender).get(_invites_url(project, invite.id)),
            _client().get(_join_url(invite)),
            _client(invitee).get(_join_url(invite)),
            _answer(_user(), invite),
            _answer(invitee, invite),
            _answer(invitee, invite),
            _client(sender).delete(_invites_url(project, invite.id)),
        ]

        assert [response.status_code for response in responses] == [200, 200, 200, 200, 200, 403, 200, 400, 204]
        for response in responses:
            assert invite.token not in response.content.decode()
        # The stored text of the email holds the link.
        for response in responses[2:5]:
            assert "message" not in response.json()

    def test_a_visitor_sees_only_what_the_page_shows(self, project):
        Project.objects.filter(pk=project.pk).update(description="internal")
        invite = _invite(project, "invitee@corp.com", _project_admin(project, ADMIN))

        answer = _client().get(_join_url(invite)).json()

        assert set(answer) == {
            "id",
            "project",
            "workspace",
            "role",
            "accepted",
            "responded_at",
            "expires_at",
            "is_invitee",
        }
        assert answer["project"] == {"id": str(project.id), "name": project.name}
        assert answer["is_invitee"] is None
        assert "invitee@corp.com" not in str(answer)

    def test_somebody_signed_in_learns_whether_it_is_theirs(self, project):
        invitee = _user()
        invite = _invite(project, invitee.email.upper(), _project_admin(project, ADMIN))

        assert _client(invitee).get(_join_url(invite)).json()["is_invitee"] is True
        assert _client(_user()).get(_join_url(invite)).json()["is_invitee"] is False

    def test_the_expiry_is_seven_days_after_the_creation(self, project):
        sender = _project_admin(project, ADMIN)
        invite = _invite(project, "invitee@corp.com", sender)
        expected = (invite.created_at + timedelta(days=7)).isoformat().replace("+00:00", "Z")

        assert _client().get(_join_url(invite)).json()["expires_at"] == expected
        assert _client(sender).get(_invites_url(project, invite.id)).json()["expires_at"] == expected

    def test_a_withdrawn_invitation_is_gone(self, project):
        invitee = _user()
        sender = _project_admin(project, ADMIN)
        invite = _invite(project, invitee.email, sender)
        assert _client(sender).delete(_invites_url(project, invite.id)).status_code == status.HTTP_204_NO_CONTENT

        assert _client().get(_join_url(invite)).status_code == status.HTTP_404_NOT_FOUND
        assert _answer(invitee, invite).status_code == status.HTTP_404_NOT_FOUND
