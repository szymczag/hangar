# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A restricted guest (``guest_view_all_features=False``) may only list the
sub-work items of a work item they created, and then only the ones they
created themselves, the same rule issue detail and the issue list apply.

The parent check answers 403; the children are filtered, not refused. Members
and unrestricted guests see every child. The legacy epic children route
inherits the same view and so the same rule. ``group_by`` is accepted only from
an allow-list of row keys; anything else is a 400.
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Issue, Project, ProjectMember, State, User, WorkspaceMember

SUB_ISSUES_URL = "/api/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/sub-issues/"
EPIC_ISSUES_URL = "/api/workspaces/{slug}/projects/{project_id}/epics/{epic_id}/issues/"


def _make_issue(name, project, workspace, author, parent=None):
    # BaseModel.save overwrites created_by from the request user, so set it explicitly.
    issue = Issue(name=name, project=project, workspace=workspace, parent=parent)
    issue.save(created_by_id=author.id)
    return issue


def _make_user(workspace, project, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def _child_ids(response):
    return {str(row["id"]) for row in response.data["sub_issues"]}


@pytest.fixture
def project(db, workspace, create_user):
    """guest_view_all_features defaults to False; the owner is a project admin."""
    project = Project.objects.create(name="Sub Items", identifier="SUBI", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


@pytest.fixture
def guest(workspace, project):
    return _make_user(workspace, project, role=5)


@pytest.fixture
def tree(workspace, project, create_user, guest):
    """A parent created by the admin and one created by the guest, each with
    one child by the admin and one by the guest."""
    guest_user, _ = guest
    foreign_parent = _make_issue("foreign parent", project, workspace, create_user)
    own_parent = _make_issue("own parent", project, workspace, guest_user)
    return {
        "foreign_parent": foreign_parent,
        "own_parent": own_parent,
        "foreign_parent_children": {
            str(_make_issue("admin child", project, workspace, create_user, parent=foreign_parent).id),
            str(_make_issue("guest child", project, workspace, guest_user, parent=foreign_parent).id),
        },
        "own_parent_admin_child": str(
            _make_issue("admin child", project, workspace, create_user, parent=own_parent).id
        ),
        "own_parent_guest_child": str(_make_issue("guest child", project, workspace, guest_user, parent=own_parent).id),
    }


def _url(workspace, project, issue):
    return SUB_ISSUES_URL.format(slug=workspace.slug, project_id=project.id, issue_id=issue.id)


@pytest.mark.contract
@pytest.mark.django_db
class TestGuestSubIssuesScope:
    def test_guest_refused_for_parent_they_did_not_create(self, guest, workspace, project, tree):
        _, client = guest
        response = client.get(_url(workspace, project, tree["foreign_parent"]))
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "sub_issues" not in response.data

    def test_guest_sees_only_own_children_of_own_parent(self, guest, workspace, project, tree):
        _, client = guest
        response = client.get(_url(workspace, project, tree["own_parent"]))
        assert response.status_code == status.HTTP_200_OK
        assert _child_ids(response) == {tree["own_parent_guest_child"]}
        assert tree["own_parent_admin_child"] not in {
            issue_id for ids in response.data["state_distribution"].values() for issue_id in ids
        }

    def test_guest_filter_also_applies_when_grouped(self, guest, workspace, project, tree):
        _, client = guest
        response = client.get(_url(workspace, project, tree["own_parent"]) + "?group_by=state_group")
        assert response.status_code == status.HTTP_200_OK
        grouped = {str(row["id"]) for rows in response.data["sub_issues"].values() for row in rows}
        assert grouped == {tree["own_parent_guest_child"]}

    # Row keys outside the allow-list (the old code grouped by any of them) and a non-key.
    @pytest.mark.parametrize("group_by", ["name", "sequence_id", "updated_by", "link_count", "description_html"])
    def test_group_by_outside_allow_list_is_rejected(self, workspace, project, tree, group_by):
        _, client = _make_user(workspace, project, role=15)
        response = client.get(_url(workspace, project, tree["foreign_parent"]), {"group_by": group_by})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "sub_issues" not in response.data

    def test_member_unaffected(self, workspace, project, tree):
        _, client = _make_user(workspace, project, role=15)
        response = client.get(_url(workspace, project, tree["foreign_parent"]))
        assert response.status_code == status.HTTP_200_OK
        assert _child_ids(response) == tree["foreign_parent_children"]

    def test_unrestricted_guest_unaffected(self, guest, workspace, project, tree):
        project.guest_view_all_features = True
        project.save(update_fields=["guest_view_all_features"])
        _, client = guest
        response = client.get(_url(workspace, project, tree["foreign_parent"]))
        assert response.status_code == status.HTTP_200_OK
        assert _child_ids(response) == tree["foreign_parent_children"]
        response = client.get(_url(workspace, project, tree["own_parent"]))
        assert _child_ids(response) == {tree["own_parent_admin_child"], tree["own_parent_guest_child"]}


@pytest.mark.contract
@pytest.mark.django_db
class TestGuestEpicChildrenScope:
    def test_epic_route_applies_the_same_rule(self, session_client, guest, workspace, project, create_user):
        guest_user, client = guest
        State.objects.create(
            name="Todo", group="unstarted", color="#ff0000", project=project, workspace=workspace, default=True
        )
        enabled = session_client.patch(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/epic-settings/",
            {"is_epic_enabled": True},
            format="json",
        )
        assert enabled.status_code == status.HTTP_200_OK
        created = session_client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/epics/", {"name": "Epic"}, format="json"
        )
        assert created.status_code == status.HTTP_201_CREATED, created.data
        epic = Issue.objects.get(pk=created.data["id"])
        admin_child = _make_issue("admin child", project, workspace, create_user, parent=epic)
        guest_child = _make_issue("guest child", project, workspace, guest_user, parent=epic)
        url = EPIC_ISSUES_URL.format(slug=workspace.slug, project_id=project.id, epic_id=epic.id)

        assert client.get(url).status_code == status.HTTP_403_FORBIDDEN

        Issue.objects.filter(pk=epic.pk).update(created_by=guest_user)
        response = client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert _child_ids(response) == {str(guest_child.id)}

        admin_response = session_client.get(url)
        assert _child_ids(admin_response) == {str(admin_child.id), str(guest_child.id)}
