# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``sub_issues_count`` counts only the children the caller may see.

A restricted guest (``guest_view_all_features=False``) sees only the work items
they created, in the issue list and in the sub-work item list alike. The count
on a parent follows the same rule, so it never reveals how many children other
people added: on the issue list, on issue detail and on each row of the
sub-work item list (the grandchildren). Members and unrestricted guests count
every child. The rule is one subquery in the count, not a query per row.
"""

from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Issue, Project, ProjectMember, State, User, WorkspaceMember

ISSUES_URL = "/api/workspaces/{slug}/projects/{project_id}/issues/"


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


@pytest.fixture
def project(db, workspace, create_user):
    """guest_view_all_features defaults to False; the owner is a project admin."""
    project = Project.objects.create(name="Counts", identifier="CNT", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(
        name="Todo", group="unstarted", color="#ff0000", project=project, workspace=workspace, default=True
    )
    return project


@pytest.fixture
def guest(workspace, project):
    return _make_user(workspace, project, role=5)


@pytest.fixture
def tree(workspace, project, create_user, guest):
    """A parent the guest created, with one child by the guest and one by the
    admin; the guest's child has one grandchild by each of them too."""
    guest_user, _ = guest
    parent = _make_issue("parent", project, workspace, guest_user)
    guest_child = _make_issue("guest child", project, workspace, guest_user, parent=parent)
    _make_issue("admin child", project, workspace, create_user, parent=parent)
    _make_issue("guest grandchild", project, workspace, guest_user, parent=guest_child)
    _make_issue("admin grandchild", project, workspace, create_user, parent=guest_child)
    return {"parent": parent, "guest_child": guest_child}


def _list_counts(client, workspace, project):
    response = client.get(ISSUES_URL.format(slug=workspace.slug, project_id=project.id))
    assert response.status_code == status.HTTP_200_OK
    return {row["name"]: row["sub_issues_count"] for row in response.data["results"]}


def _detail_count(client, workspace, project, issue):
    response = client.get(f"{ISSUES_URL.format(slug=workspace.slug, project_id=project.id)}{issue.id}/")
    assert response.status_code == status.HTTP_200_OK
    return response.data["sub_issues_count"]


def _sub_issue_counts(client, workspace, project, issue):
    url = f"{ISSUES_URL.format(slug=workspace.slug, project_id=project.id)}{issue.id}/sub-issues/"
    response = client.get(url)
    assert response.status_code == status.HTTP_200_OK
    return {row["name"]: row["sub_issues_count"] for row in response.data["sub_issues"]}


@pytest.mark.contract
@pytest.mark.django_db
class TestSubIssuesCountScope:
    def test_restricted_guest_counts_only_their_own_children(self, guest, workspace, project, tree):
        _, client = guest
        counts = _list_counts(client, workspace, project)
        assert counts["parent"] == 1
        assert counts["guest child"] == 1
        assert _detail_count(client, workspace, project, tree["parent"]) == 1
        # The grandchildren behind the one child the guest sees.
        assert _sub_issue_counts(client, workspace, project, tree["parent"]) == {"guest child": 1}

    def test_member_counts_every_child(self, workspace, project, tree):
        _, client = _make_user(workspace, project, role=15)
        counts = _list_counts(client, workspace, project)
        assert counts["parent"] == 2
        assert counts["guest child"] == 2
        assert _detail_count(client, workspace, project, tree["parent"]) == 2
        assert _sub_issue_counts(client, workspace, project, tree["parent"]) == {"guest child": 2, "admin child": 0}

    def test_guest_with_view_all_counts_every_child(self, guest, workspace, project, tree):
        project.guest_view_all_features = True
        project.save(update_fields=["guest_view_all_features"])
        _, client = guest
        counts = _list_counts(client, workspace, project)
        assert counts["parent"] == 2
        assert counts["guest child"] == 2
        assert _detail_count(client, workspace, project, tree["parent"]) == 2
        assert _sub_issue_counts(client, workspace, project, tree["parent"]) == {"guest child": 2, "admin child": 0}

    def test_a_guest_restricted_elsewhere_counts_every_child_here(self, workspace, project, create_user, tree):
        """The rule follows the project of the child, not any guest role the caller holds."""
        user, client = _make_user(workspace, project, role=15)
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=other, member=user, workspace=workspace, role=5)
        assert _detail_count(client, workspace, project, tree["parent"]) == 2

    def test_the_count_adds_no_query_per_row(self, guest, workspace, project, tree):
        guest_user, client = guest
        url = ISSUES_URL.format(slug=workspace.slug, project_id=project.id)
        with CaptureQueriesContext(connection) as few:
            assert client.get(url).status_code == status.HTTP_200_OK
        for index in range(5):
            parent = _make_issue(f"more {index}", project, workspace, guest_user)
            _make_issue(f"more child {index}", project, workspace, guest_user, parent=parent)
        with CaptureQueriesContext(connection) as many:
            response = client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 13
        assert len(many.captured_queries) == len(few.captured_queries)
