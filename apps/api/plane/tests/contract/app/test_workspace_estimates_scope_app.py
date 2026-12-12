# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The workspace estimates list follows the project list's visibility.

A workspace admin sees the estimates of every project; a member sees those of
projects they are an active member of plus public ones; a guest only those of
projects they are an active member of. The list is not cached, so a removed
membership or a new estimate shows on the next request.
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Estimate, Project, ProjectMember, User, WorkspaceMember

URL = "/api/workspaces/{slug}/estimates/"
PRIVATE, PUBLIC = 0, 2


def _make_client(workspace, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def _project_with_estimate(workspace, owner, identifier, network):
    project = Project.objects.create(
        name=f"Project {identifier}", identifier=identifier, workspace=workspace, network=network
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    estimate = Estimate.objects.create(name=f"Estimate {identifier}", project=project, workspace=workspace)
    project.estimate = estimate
    project.save(update_fields=["estimate"])
    return project, estimate


@pytest.fixture
def estimates(db, workspace, create_user):
    """A private project nobody but the owner belongs to, a public one, and a
    private one the test callers join."""
    _, secret = _project_with_estimate(workspace, create_user, "SECR", PRIVATE)
    _, public = _project_with_estimate(workspace, create_user, "PUBL", PUBLIC)
    joined_project, joined = _project_with_estimate(workspace, create_user, "JOIN", PRIVATE)
    return {"secret": str(secret.id), "public": str(public.id), "joined": str(joined.id), "project": joined_project}


def _listed(client, workspace):
    response = client.get(URL.format(slug=workspace.slug))
    assert response.status_code == status.HTTP_200_OK, response.data
    return {str(row["id"]) for row in response.data}


@pytest.mark.contract
@pytest.mark.django_db
class TestWorkspaceEstimatesScope:
    @pytest.mark.parametrize(
        ("role", "visible"),
        [
            (20, {"secret", "public", "joined"}),
            (15, {"public", "joined"}),
            (5, {"joined"}),
        ],
    )
    def test_visibility_per_workspace_role(self, workspace, estimates, role, visible):
        user, client = _make_client(workspace, role=role)
        ProjectMember.objects.create(project=estimates["project"], member=user, workspace=workspace, role=role)
        assert _listed(client, workspace) == {estimates[key] for key in visible}

    def test_removed_membership_is_reflected_immediately(self, workspace, estimates):
        user, client = _make_client(workspace, role=5)
        membership = ProjectMember.objects.create(
            project=estimates["project"], member=user, workspace=workspace, role=5
        )
        assert _listed(client, workspace) == {estimates["joined"]}

        membership.is_active = False
        membership.save(update_fields=["is_active"])
        assert _listed(client, workspace) == set()

    def test_new_estimate_is_listed_on_the_next_request(self, workspace, estimates, create_user):
        _, client = _make_client(workspace, role=20)
        before = _listed(client, workspace)
        _, added = _project_with_estimate(workspace, create_user, "NEWE", PRIVATE)
        assert _listed(client, workspace) == before | {str(added.id)}
