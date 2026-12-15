# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``sub_issues_count`` counts only the children the caller may see.

A restricted guest (``guest_view_all_features=False``) sees only the work items
they created, in the issue list and in the sub-work item list alike. The count
on a parent follows the same rule, so it never reveals how many children other
people added: on the issue list, on issue detail and on each row of the
sub-work item list (the grandchildren). Members and unrestricted guests count
every child. Only children in the parent's own project count, as in the
sub-work item list. The rule is one subquery in the count, not a query per row.
"""

from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    Issue,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)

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
    # A child in another project: the sub-work item list never shows it.
    elsewhere = Project.objects.create(name="Elsewhere", identifier="ELS", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=elsewhere, member=guest_user, workspace=workspace, role=15)
    _make_issue("guest child elsewhere", elsewhere, workspace, guest_user, parent=parent)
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


def _annotated_issues(view_class, user, workspace, project, method="apply_annotations"):
    view = view_class()
    view.request = SimpleNamespace(user=user)
    view.kwargs = {"slug": workspace.slug, "project_id": project.id}
    if method == "apply_annotations":
        return view.apply_annotations(Issue.issue_objects.filter(project=project))
    return view.get_queryset()


def _issue_views():
    """Every view whose annotation counts the children of work items, with how to read it."""
    from plane.api.views.issue import IssueDetailAPIEndpoint
    from plane.app.views.cycle.issue import CycleIssueViewSet
    from plane.app.views.module.issue import ModuleIssueViewSet
    from plane.app.views.view.base import WorkspaceViewIssuesViewSet
    from plane.ext.views.epic import EpicPaginatedViewSet

    return {
        "v1 work items": (IssueDetailAPIEndpoint, "get_queryset"),
        "cycle issues": (CycleIssueViewSet, "apply_annotations"),
        "module issues": (ModuleIssueViewSet, "apply_annotations"),
        "workspace views": (WorkspaceViewIssuesViewSet, "apply_annotations"),
        # The epic list's own base queryset keeps epics only; the count is what is checked.
        "epics": (EpicPaginatedViewSet, "get_queryset"),
    }


def _parent_count(name, user, workspace, project, parent):
    view_class, method = _issue_views()[name]
    with mock.patch.object(
        view_class, "get_base_queryset", create=True, return_value=Issue.issue_objects.filter(project=project)
    ):
        queryset = _annotated_issues(view_class, user, workspace, project, method)
        return queryset.get(pk=parent.pk).sub_issues_count or 0


def _relation_count(view_class, model, relation, user, workspace, project, parent, create_user):
    """A v1 cycle or module issue row's count for the parent."""
    if model is CycleIssue:
        container = Cycle.objects.create(name="C", project=project, workspace=workspace, owned_by=create_user)
        CycleIssue.objects.create(cycle=container, issue=parent, project=project, workspace=workspace)
    else:
        container = Module.objects.create(name="M", project=project, workspace=workspace)
        ModuleIssue.objects.create(module=container, issue=parent, project=project, workspace=workspace)
    view = view_class()
    view.request = SimpleNamespace(user=user)
    view.kwargs = {"slug": workspace.slug, "project_id": project.id, relation: container.id}
    return view.get_queryset().get(issue_id=parent.id).sub_issues_count or 0


@pytest.mark.contract
@pytest.mark.django_db
class TestEveryCountingViewAppliesTheRule:
    @pytest.mark.parametrize("name", ["v1 work items", "cycle issues", "module issues", "workspace views", "epics"])
    @pytest.mark.parametrize("caller,expected", [("guest", 1), ("member", 2), ("guest with view-all", 2)])
    def test_the_count_of_each_view(self, name, caller, expected, guest, workspace, project, tree):
        user = _caller(caller, guest, workspace, project)
        assert _parent_count(name, user, workspace, project, tree["parent"]) == expected

    @pytest.mark.parametrize("kind", ["cycle", "module"])
    @pytest.mark.parametrize("caller,expected", [("guest", 1), ("member", 2), ("guest with view-all", 2)])
    def test_the_count_of_v1_cycle_and_module_rows(
        self, kind, caller, expected, guest, workspace, project, tree, create_user
    ):
        from plane.api.views.cycle import CycleIssueListCreateAPIEndpoint
        from plane.api.views.module import ModuleIssueListCreateAPIEndpoint

        user = _caller(caller, guest, workspace, project)
        view_class, model, relation = (
            (CycleIssueListCreateAPIEndpoint, CycleIssue, "cycle_id")
            if kind == "cycle"
            else (ModuleIssueListCreateAPIEndpoint, ModuleIssue, "module_id")
        )
        count = _relation_count(view_class, model, relation, user, workspace, project, tree["parent"], create_user)
        assert count == expected

    def test_an_inactive_guest_membership_restricts_nothing_and_reads_nothing(self, guest, workspace, project, tree):
        """Only an active guest membership is restricted, as in the issue list; an
        inactive one cannot read the project at all."""
        guest_user, client = guest
        ProjectMember.objects.filter(project=project, member=guest_user).update(is_active=False)
        response = client.get(f"{ISSUES_URL.format(slug=workspace.slug, project_id=project.id)}{tree['parent'].id}/")
        assert response.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        assert _parent_count("v1 work items", guest_user, workspace, project, tree["parent"]) == 2


def _caller(caller, guest, workspace, project):
    if caller == "member":
        return _make_user(workspace, project, role=15)[0]
    if caller == "guest with view-all":
        project.guest_view_all_features = True
        project.save(update_fields=["guest_view_all_features"])
    return guest[0]
