# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Regression tests for SECUR-234.

``ProjectJoinEndpoint.post`` looked up the accepting user's existing
``ProjectMember`` row by ``(workspace_id, member)`` and omitted ``project_id``.
Accepting an invitation to project Y therefore reactivated whatever membership
row the user already had in the workspace -- typically a project they had been
removed from -- while project Y itself never received a membership row at all.
A companion no-op, ``project_member.role = project_member.role``, left the
stale row at its original role, so a removed ADMIN returned as ADMIN even
though the new invite was for a GUEST.
"""

import uuid

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    Project,
    ProjectMember,
    ProjectMemberInvite,
    User,
    WorkspaceMember,
)

ADMIN = 20
MEMBER = 15
GUEST = 5


@pytest.fixture
def member(workspace):
    """A workspace member: a workspace admin cannot be invited to a project as a guest."""
    user = User.objects.create(email="member@plane.so", username="member")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=MEMBER)
    return user


def _join_url(slug: str, project_id: uuid.UUID, pk: uuid.UUID) -> str:
    return f"/api/workspaces/{slug}/projects/{project_id}/join/{pk}/"


def _make_project(workspace, name: str, identifier: str) -> Project:
    return Project.objects.create(name=name, identifier=identifier, workspace=workspace)


def _make_invite(project: Project, email: str, role: int) -> ProjectMemberInvite:
    # Sent by a project admin, as every invitation is.
    ProjectMember.objects.get_or_create(project=project, member=project.workspace.owner, defaults={"role": ADMIN})
    invite = ProjectMemberInvite(project=project, email=email, token=uuid.uuid4().hex, role=role)
    invite.save(created_by_id=project.workspace.owner_id)
    return invite


def _accept(user, invite: ProjectMemberInvite):
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(
        _join_url(invite.workspace.slug, invite.project_id, invite.id),
        {"token": invite.token, "accepted": True},
        format="json",
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectJoinCrossProjectActivation:
    def test_accepting_invite_creates_membership_on_the_invited_project(self, workspace, member):
        """The invited project gets the membership, even when another one already exists."""
        old_project = _make_project(workspace, "Sensitive Project", "SNS")
        invited_project = _make_project(workspace, "New Project", "NEW")
        ProjectMember.objects.create(project=old_project, member=member, role=ADMIN, is_active=False)
        invite = _make_invite(invited_project, member.email, GUEST)

        response = _accept(member, invite)

        assert response.status_code == status.HTTP_200_OK
        membership = ProjectMember.objects.get(project=invited_project, member=member)
        assert membership.is_active is True
        assert membership.role == GUEST

    def test_accepting_invite_does_not_reactivate_membership_on_another_project(self, workspace, member):
        """A membership the user was removed from stays inactive and keeps its role."""
        old_project = _make_project(workspace, "Sensitive Project", "SNS")
        invited_project = _make_project(workspace, "New Project", "NEW")
        removed = ProjectMember.objects.create(project=old_project, member=member, role=ADMIN, is_active=False)
        invite = _make_invite(invited_project, member.email, GUEST)

        response = _accept(member, invite)

        assert response.status_code == status.HTTP_200_OK
        removed.refresh_from_db()
        assert removed.is_active is False
        assert removed.role == ADMIN

    def test_reactivating_membership_on_the_invited_project_applies_the_invite_role(self, workspace, member):
        """Re-joining a project the user was removed from grants the invite's role, not the old one."""
        invited_project = _make_project(workspace, "New Project", "NEW")
        removed = ProjectMember.objects.create(project=invited_project, member=member, role=ADMIN, is_active=False)
        invite = _make_invite(invited_project, member.email, GUEST)

        response = _accept(member, invite)

        assert response.status_code == status.HTTP_200_OK
        removed.refresh_from_db()
        assert removed.is_active is True
        assert removed.role == GUEST


@pytest.mark.contract
@pytest.mark.django_db
class TestSignInAfterProjectJoin:
    """The join endpoint applies a project invitation; signing in later applies nothing more."""

    def test_signing_in_after_joining_neither_fails_nor_re_adds_a_removed_member(self, workspace, member):
        from plane.authentication.utils.workspace_project_join import process_workspace_project_invitations

        member.is_email_verified = True
        member.save(update_fields=["is_email_verified"])
        project = _make_project(workspace, "New Project", "NEW")
        invite = _make_invite(project, member.email, GUEST)
        assert _accept(member, invite).status_code == status.HTTP_200_OK
        # an admin removes the member afterwards
        ProjectMember.objects.filter(project=project, member=member).update(is_active=False)

        process_workspace_project_invitations(member)

        membership = ProjectMember.objects.get(project=project, member=member)
        assert membership.is_active is False
