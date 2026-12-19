# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for looking up a published project's anchor by project id.

The anchor is the board's share link. Only an active member of the project
receives it by project id: from ``/api/public/workspaces/<slug>/projects/<id>/anchor/``
and from the ``anchor`` field of the workspace project list. Without a session the
lookup is refused (401); anyone else gets the same 404 as for a project that is
not published, and a null ``anchor`` in the project list.
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import DeployBoard, Project, ProjectMember, User, WorkspaceMember


def _anchor_url(slug, project_id):
    return f"/api/public/workspaces/{slug}/projects/{project_id}/anchor/"


@pytest.fixture
def project(db, workspace):
    return Project.objects.create(name="Published Project", identifier="PUB", workspace=workspace, network=2)


@pytest.fixture
def board(db, workspace, project):
    return DeployBoard.objects.create(
        workspace=workspace, project=project, entity_name="project", entity_identifier=project.id
    )


def _client(workspace, *, workspace_role=15, project=None, project_active=True):
    unique_id = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{unique_id}@example.com", username=f"user_{unique_id}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role)
    if project is not None:
        ProjectMember.objects.create(
            project=project, member=user, workspace=workspace, role=15, is_active=project_active
        )
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectAnchorLookup:
    def test_project_member_gets_anchor(self, workspace, project, board):
        client, _ = _client(workspace, project=project)

        response = client.get(_anchor_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["anchor"] == board.anchor

    def test_anonymous_visitor_is_refused(self, workspace, project, board):
        response = APIClient().get(_anchor_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert board.anchor not in response.content.decode()

    def test_non_member_gets_unpublished_response(self, workspace, project, board):
        client, user = _client(workspace)
        unpublished = Project.objects.create(name="Unpublished", identifier="UNP", workspace=workspace)
        ProjectMember.objects.create(project=unpublished, member=user, workspace=workspace, role=15)

        published_response = client.get(_anchor_url(workspace.slug, project.id))
        unpublished_response = client.get(_anchor_url(workspace.slug, unpublished.id))

        assert published_response.status_code == status.HTTP_404_NOT_FOUND
        assert published_response.data == unpublished_response.data

    def test_workspace_admin_who_is_not_a_member_is_refused(self, workspace, project, board):
        client, _ = _client(workspace, workspace_role=20)

        response = client.get(_anchor_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_inactive_member_is_refused(self, workspace, project, board):
        client, _ = _client(workspace, project=project, project_active=False)

        response = client.get(_anchor_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_member_of_another_project_is_refused(self, workspace, project, board):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace)
        client, _ = _client(workspace, project=other)

        response = client.get(_anchor_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectListAnchor:
    """``GET /api/workspaces/<slug>/projects/details/`` names the anchor to members only."""

    def _anchor_of(self, client, workspace, project):
        response = client.get(f"/api/workspaces/{workspace.slug}/projects/details/")
        assert response.status_code == status.HTTP_200_OK
        rows = [row for row in response.json() if row["id"] == str(project.id)]
        assert len(rows) == 1
        return rows[0]["anchor"]

    def test_project_member_sees_anchor(self, workspace, project, board):
        client, _ = _client(workspace, project=project)

        assert self._anchor_of(client, workspace, project) == board.anchor

    def test_workspace_admin_who_is_not_a_member_sees_no_anchor(self, workspace, project, board):
        client, _ = _client(workspace, workspace_role=20)

        assert self._anchor_of(client, workspace, project) is None

    def test_workspace_member_browsing_a_public_project_sees_no_anchor(self, workspace, project, board):
        client, _ = _client(workspace, workspace_role=15)

        assert self._anchor_of(client, workspace, project) is None

    def test_inactive_member_sees_no_anchor(self, workspace, project, board):
        client, _ = _client(workspace, workspace_role=20, project=project, project_active=False)

        assert self._anchor_of(client, workspace, project) is None


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectRetrieveAnchor:
    """``GET /api/workspaces/<slug>/projects/<id>/`` names the anchor to members only."""

    def _url(self, workspace, project):
        return f"/api/workspaces/{workspace.slug}/projects/{project.id}/"

    def test_project_member_sees_anchor(self, workspace, project, board):
        client, _ = _client(workspace, project=project)

        response = client.get(self._url(workspace, project))

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["anchor"] == board.anchor

    @pytest.mark.parametrize("workspace_role", [20, 15])
    def test_non_member_does_not_see_anchor(self, workspace, project, board, workspace_role):
        client, _ = _client(workspace, workspace_role=workspace_role)

        response = client.get(self._url(workspace, project))

        assert response.json().get("anchor") is None
        assert board.anchor not in response.content.decode()

    def test_inactive_member_does_not_see_anchor(self, workspace, project, board):
        client, _ = _client(workspace, workspace_role=20, project=project, project_active=False)

        response = client.get(self._url(workspace, project))

        assert response.json().get("anchor") is None
        assert board.anchor not in response.content.decode()


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectCopyListAnchor:
    """The project shape returned by duplicate follows the same member rule."""

    def test_anchor_only_for_active_members(self, workspace, project, board):
        from plane.ext.views.project_copy import _project_list_queryset

        _, member = _client(workspace, project=project)
        _, admin = _client(workspace, workspace_role=20)
        _, inactive = _client(workspace, project=project, project_active=False)

        def anchor_for(user):
            return _project_list_queryset(user, workspace.slug).get(pk=project.pk).anchor

        assert anchor_for(member) == board.anchor
        assert anchor_for(admin) is None
        assert anchor_for(inactive) is None
