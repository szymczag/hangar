# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Creating invitations takes ``emails`` as a list of ``{"email", "role"}`` objects.

``role`` is optional and must be one of the workspace roles (5, 15, 20), as an
integer or its ASCII digits. Any other shape is refused with 400, never 500,
for workspace and project invitations alike.
"""

from unittest.mock import patch

import pytest
from rest_framework import status

from plane.db.models import Project, ProjectMember, ProjectMemberInvite, WorkspaceMemberInvite

MALFORMED = [
    ["invitee@plane.so"],
    "invitee@plane.so",
    {"email": "invitee@plane.so", "role": 5},
    [{"email": "invitee@plane.so", "role": "admin"}],
    # isdigit() accepts a superscript digit that int() cannot parse
    [{"email": "invitee@plane.so", "role": "²"}],
    [{"email": "invitee@plane.so", "role": None}],
    [{"email": "invitee@plane.so", "role": True}],
    [{"email": "invitee@plane.so", "role": 10}],
    [{"email": "invitee@plane.so", "role": -1}],
    [{"email": 5, "role": 5}],
    [{"role": 5}],
]


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Payload", identifier="PAY", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20, is_active=True)
    return project


@pytest.mark.contract
@pytest.mark.django_db
class TestWorkspaceInvitationPayload:
    @pytest.mark.parametrize("emails", MALFORMED)
    def test_malformed_emails_are_refused(self, session_client, workspace, emails):
        response = session_client.post(
            f"/api/workspaces/{workspace.slug}/invitations/", {"emails": emails}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not WorkspaceMemberInvite.objects.filter(workspace=workspace).exists()

    @pytest.mark.parametrize("role", [15, "15"])
    def test_list_of_objects_is_accepted(self, session_client, workspace, role):
        with patch("plane.app.views.workspace.invite.workspace_invitation.delay") as send:
            response = session_client.post(
                f"/api/workspaces/{workspace.slug}/invitations/",
                {"emails": [{"email": "Invitee@plane.so", "role": role}]},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert WorkspaceMemberInvite.objects.filter(workspace=workspace, email="invitee@plane.so", role=15).exists()
        send.assert_called_once()

    def test_an_entry_without_a_role_is_a_guest_invitation(self, session_client, workspace):
        with patch("plane.app.views.workspace.invite.workspace_invitation.delay"):
            response = session_client.post(
                f"/api/workspaces/{workspace.slug}/invitations/",
                {"emails": [{"email": "guest@plane.so"}]},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert WorkspaceMemberInvite.objects.get(workspace=workspace, email="guest@plane.so").role == 5


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectInvitationPayload:
    @pytest.mark.parametrize("emails", MALFORMED)
    def test_malformed_emails_are_refused(self, session_client, workspace, project, emails):
        response = session_client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/invitations/", {"emails": emails}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not ProjectMemberInvite.objects.filter(project=project).exists()

    def test_an_entry_without_a_role_is_a_guest_invitation(self, session_client, workspace, project):
        with patch("plane.app.views.project.invite.project_invitation.delay"):
            response = session_client.post(
                f"/api/workspaces/{workspace.slug}/projects/{project.id}/invitations/",
                {"emails": [{"email": "guest@plane.so"}]},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert ProjectMemberInvite.objects.get(project=project, email="guest@plane.so").role == 5
