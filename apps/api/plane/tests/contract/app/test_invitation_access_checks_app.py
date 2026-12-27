# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What an invitation may grant, and what its public endpoint may show.

A project invitation adds somebody to a project. It does not undo a removal
from the workspace: only an invitation to the workspace does. And the public
endpoint of a workspace invitation answers anybody who holds its id, so it must
not carry the token that accepts it.
"""

import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.workspace_invitation_task import workspace_invitation
from plane.db.models import (
    Project,
    ProjectMember,
    ProjectMemberInvite,
    User,
    WorkspaceMember,
    WorkspaceMemberInvite,
)

ADMIN = 20
MEMBER = 15


@pytest.fixture
def invitee(db):
    return User.objects.create(email="invitee@corp.com", username=uuid.uuid4().hex)


@pytest.fixture
def project_invite(workspace, invitee, create_user):
    project = Project.objects.create(name="Project", identifier="PRJ", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    invite = ProjectMemberInvite(project=project, email=invitee.email, token=uuid.uuid4().hex, role=MEMBER)
    # An admin of the workspace sent it: only then may accepting add a membership.
    invite.save(created_by_id=create_user.id)
    return invite


def _answer(user, invite, accepted=True):
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(
        f"/api/workspaces/{invite.workspace.slug}/projects/{invite.project_id}/join/{invite.id}/",
        {"token": invite.token, "accepted": accepted},
        format="json",
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectInvitationAfterRemovalFromTheWorkspace:
    def test_it_does_not_bring_a_removed_member_back(self, workspace, invitee, project_invite):
        removed = WorkspaceMember.objects.create(workspace=workspace, member=invitee, role=ADMIN, is_active=False)

        response = _answer(invitee, project_invite)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        removed.refresh_from_db()
        assert removed.is_active is False
        assert not ProjectMember.objects.filter(member=invitee, is_active=True).exists()

    def test_a_refused_invitation_is_not_spent(self, workspace, invitee, project_invite):
        """It works again once the workspace has let the person back in."""
        membership = WorkspaceMember.objects.create(workspace=workspace, member=invitee, role=MEMBER, is_active=False)
        assert _answer(invitee, project_invite).status_code == status.HTTP_403_FORBIDDEN
        project_invite.refresh_from_db()
        assert project_invite.responded_at is None

        membership.is_active = True
        membership.save(update_fields=["is_active"])

        assert _answer(invitee, project_invite).status_code == status.HTTP_200_OK
        assert ProjectMember.objects.filter(
            project=project_invite.project, member=invitee, role=MEMBER, is_active=True
        ).exists()

    def test_a_removed_member_may_still_decline(self, workspace, invitee, project_invite):
        WorkspaceMember.objects.create(workspace=workspace, member=invitee, role=MEMBER, is_active=False)

        assert _answer(invitee, project_invite, accepted=False).status_code == status.HTTP_200_OK

        project_invite.refresh_from_db()
        assert project_invite.accepted is False
        assert project_invite.responded_at is not None

    def test_somebody_new_to_the_workspace_still_joins(self, workspace, invitee, project_invite):
        assert _answer(invitee, project_invite).status_code == status.HTTP_200_OK
        assert WorkspaceMember.objects.filter(workspace=workspace, member=invitee, is_active=True).exists()


@pytest.mark.contract
@pytest.mark.django_db
def test_the_public_invitation_does_not_carry_its_token(workspace, create_user):
    """The task stores the email's text, link included, so the row itself holds the token twice."""
    invite = WorkspaceMemberInvite.objects.create(
        workspace=workspace,
        email="invitee@corp.com",
        token=uuid.uuid4().hex,
        role=MEMBER,
        created_by=create_user,
        expires_at=timezone.now() + timedelta(days=7),
    )
    with patch("plane.bgtasks.workspace_invitation_task.enqueue_rendered_email"):
        workspace_invitation(invite.email, workspace.id, invite.token, "https://hangar.corp.com", create_user.email)
    invite.refresh_from_db()
    assert invite.token in invite.message  # otherwise this test proves nothing

    response = APIClient().get(f"/api/workspaces/{workspace.slug}/invitations/{invite.id}/join/")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["email"] == invite.email
    assert invite.token not in response.content.decode()
