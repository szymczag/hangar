# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The external API project list, lite list and detail show a caller the
projects they are an active member of, plus public projects when they are a
workspace member above guest, as the web app does.

A workspace guest does not see public projects they have not joined, and a
soft-deleted membership does not count even while it is still marked active.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import APIToken, Project, ProjectMember, User, WorkspaceMember

PRIVATE, PUBLIC = 0, 2


def _client_for(workspace, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    token = APIToken.objects.create(user=user, label="t")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return user, client


def _project(workspace, owner, name, identifier):
    project = Project.objects.create(name=name, identifier=identifier, workspace=workspace, network=PUBLIC)
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    return project


@pytest.fixture
def public(db, workspace, create_user):
    return _project(workspace, create_user, "Public Unjoined", "PUBU")


@pytest.fixture
def joined(db, workspace, create_user):
    return _project(workspace, create_user, "Public Joined", "PUBJ")


def _listed(client, workspace):
    found = {}
    for path in ("projects", "projects-lite"):
        response = client.get(f"/api/v1/workspaces/{workspace.slug}/{path}/")
        assert response.status_code == status.HTTP_200_OK, response.data
        found[path] = {str(row["id"]) for row in response.data["results"]}
    return found


def _detail(client, workspace, project):
    return client.get(f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/")


@pytest.mark.contract
@pytest.mark.django_db
class TestProjectWorkspaceGuestScope:
    def test_workspace_guest_does_not_see_unjoined_public_project(self, workspace, public, joined):
        user, client = _client_for(workspace, role=5)
        ProjectMember.objects.create(project=joined, member=user, workspace=workspace, role=5)
        assert _listed(client, workspace) == {"projects": {str(joined.id)}, "projects-lite": {str(joined.id)}}
        assert _detail(client, workspace, public).status_code == status.HTTP_404_NOT_FOUND
        assert _detail(client, workspace, joined).status_code == status.HTTP_200_OK

    def test_workspace_member_sees_unjoined_public_project(self, workspace, public, joined):
        _, client = _client_for(workspace, role=15)
        both = {str(public.id), str(joined.id)}
        assert _listed(client, workspace) == {"projects": both, "projects-lite": both}
        assert _detail(client, workspace, public).status_code == status.HTTP_200_OK

    def test_soft_deleted_membership_does_not_count(self, workspace, create_user):
        user, client = _client_for(workspace, role=15)
        private = Project.objects.create(name="Private", identifier="PRIV", workspace=workspace, network=PRIVATE)
        ProjectMember.objects.create(project=private, member=create_user, workspace=workspace, role=20)
        ProjectMember.objects.create(project=private, member=user, workspace=workspace, role=15)
        assert _detail(client, workspace, private).status_code == status.HTTP_200_OK

        ProjectMember.objects.filter(project=private, member=user).update(deleted_at=timezone.now())
        assert _listed(client, workspace) == {"projects": set(), "projects-lite": set()}
        assert _detail(client, workspace, private).status_code == status.HTTP_404_NOT_FOUND
