# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Epics apply the restricted-guest rule, as work items do.

A restricted guest (``plane/utils/guest_visibility.py``) reads only the epics
they created: the epic detail answers 403 for another user's epic, as the work
item detail does, and the bulk list by id leaves it out.
"""

import pytest

from plane.db.models import Issue, Project, ProjectMember, State
from plane.tests.contract.app.test_epic_app import create_epic, enable_epics, make_role_client


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Epic Guest Project", identifier="EGP", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.fixture
def default_state(db, project, workspace):
    return State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)


@pytest.fixture
def epics(db, session_client, workspace, project, default_state):
    """Two epics: one created by the admin, one owned by a restricted guest."""
    assert enable_epics(session_client, workspace, project).status_code == 200
    guest_client, guest = make_role_client(workspace, project, 5)
    foreign = create_epic(session_client, workspace, project, name="Foreign").data["id"]
    own = create_epic(session_client, workspace, project, name="Own").data["id"]
    Issue.objects.filter(pk=own).update(created_by=guest)
    return guest_client, foreign, own


def detail(client, workspace, project, pk):
    return client.get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/epics/{pk}/")


def bulk(client, workspace, project, *ids):
    response = client.get(
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/epics/list/?issues={','.join(map(str, ids))}"
    )
    assert response.status_code == 200
    return sorted(item["name"] for item in response.data)


@pytest.mark.contract
@pytest.mark.django_db
class TestEpicRestrictedGuest:
    def test_restricted_guest_reads_only_own_epic(self, workspace, project, epics):
        guest_client, foreign, own = epics
        assert detail(guest_client, workspace, project, foreign).status_code == 403
        assert detail(guest_client, workspace, project, own).status_code == 200
        assert bulk(guest_client, workspace, project, foreign, own) == ["Own"]

    def test_unrestricted_guest_and_admin_read_every_epic(self, session_client, workspace, project, epics):
        guest_client, foreign, own = epics
        Project.objects.filter(pk=project.pk).update(guest_view_all_features=True)
        for client in (guest_client, session_client):
            assert detail(client, workspace, project, foreign).status_code == 200
            assert bulk(client, workspace, project, foreign, own) == ["Foreign", "Own"]

    def test_member_reads_every_epic(self, workspace, project, epics):
        _, foreign, own = epics
        member_client, _ = make_role_client(workspace, project, 15)
        assert detail(member_client, workspace, project, foreign).status_code == 200
        assert bulk(member_client, workspace, project, foreign, own) == ["Foreign", "Own"]
