# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Analytics apply the restricted-guest rule.

A restricted guest (``plane/utils/guest_visibility.py``) sees only the work
items they created, so every analytics endpoint and the analytics export count
only those in a project where the caller is one. The advance analytics filters
also count cycles, modules, pages and views, so they leave such a project out.
"""

from unittest.mock import patch
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.bgtasks.analytic_plot_export import analytic_export_task
from plane.db.models import (
    AnalyticView,
    Cycle,
    CycleIssue,
    Issue,
    IssueAssignee,
    IssueLabel,
    Label,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Deals", identifier="DEAL", workspace=workspace, guest_view_all_features=False
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    state = State.objects.create(name="Todo", group="completed", project=project, workspace=workspace)
    issue = Issue.objects.create(name="Acquisition plan", project=project, workspace=workspace, state=state)
    Issue.objects.filter(id=issue.id).update(created_by=create_user)
    return project


def make_guest(project, workspace_role):
    """A user who is a guest of ``project``, with one work item of their own."""
    unique = uuid4().hex[:8]
    user = User.objects.create(email=f"guest-{unique}@hangar.test", username=f"guest_{unique}")
    WorkspaceMember.objects.create(workspace=project.workspace, member=user, role=workspace_role)
    ProjectMember.objects.create(project=project, member=user, workspace=project.workspace, role=5)
    issue = Issue.objects.create(
        name="Guest note", project=project, workspace=project.workspace, state=State.objects.get(project=project)
    )
    Issue.objects.filter(id=issue.id).update(created_by=user)
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def chart_total(response):
    return sum(row.get("count", 0) for row in response.data["data"])


def counts(user, slug, project):
    """Work items counted for ``user`` by each analytics endpoint."""
    client = client_for(user)
    base = f"/api/workspaces/{slug}"
    view = AnalyticView.objects.create(
        name=uuid4().hex,
        workspace=project.workspace,
        query={},
        query_dict={"x_axis": "priority", "y_axis": "issue_count"},
    )
    with patch("plane.bgtasks.analytic_plot_export.send_export_email") as send:
        analytic_export_task(
            email=user.email, data={"x_axis": "state_id", "y_axis": "issue_count"}, slug=slug, user_id=str(user.id)
        )
    stats = client.get(f"{base}/project-stats/?fields=total_issues,completed_issues").data
    project_stats = next(p for p in stats if p["id"] == project.id)
    return {
        "default": client.get(f"{base}/default-analytics/").data["total_issues"],
        "default_name": client.get(f"{base}/default-analytics/?name=acqui").data["total_issues"],
        "analytics": client.get(f"{base}/analytics/?x_axis=state_id&y_axis=issue_count").data["total"],
        "saved": client.get(f"{base}/saved-analytic-view/{view.id}/").data["total"],
        "export": sum(row[1] for row in send.call_args.args[3][1:]),
        "project_stats_total": project_stats["total_issues"],
        "project_stats_completed": project_stats["completed_issues"],
        "advance": client.get(f"{base}/advance-analytics/").data["total_work_items"]["count"],
        "project_chart": chart_total(
            client.get(f"{base}/projects/{project.id}/advance-analytics-charts/?type=custom-work-items&x_axis=PRIORITY")
        ),
    }


ALL = {
    "default": 2,
    "default_name": 1,
    "analytics": 2,
    "saved": 2,
    "export": 2,
    "project_stats_total": 2,
    "project_stats_completed": 2,
    "advance": 2,
    "project_chart": 2,
}

OWN = {
    "default": 1,
    "default_name": 0,
    "analytics": 1,
    "saved": 1,
    "export": 1,
    "project_stats_total": 1,
    "project_stats_completed": 1,
    # The advance analytics filters leave the project out.
    "advance": 0,
    "project_chart": 0,
}


@pytest.mark.contract
@pytest.mark.django_db
class TestAnalyticsRestrictedGuest:
    @pytest.mark.parametrize("workspace_role", [20, 15])
    def test_restricted_guest_counts_only_their_own_work_items(self, workspace, project, workspace_role):
        guest = make_guest(project, workspace_role)
        assert counts(guest, workspace.slug, project) == OWN

    def test_unrestricted_guest_and_admin_count_everything(self, workspace, project, create_user):
        guest = make_guest(project, 15)
        Project.objects.filter(id=project.id).update(guest_view_all_features=True)
        assert counts(guest, workspace.slug, project) == ALL
        assert counts(create_user, workspace.slug, project) == ALL

    def test_admin_counts_everything_with_a_restricted_guest_present(self, workspace, project, create_user):
        make_guest(project, 15)
        assert counts(create_user, workspace.slug, project) == ALL


@pytest.mark.contract
@pytest.mark.django_db
class TestAnalyticsNoneFilters:
    """The "None" filters select work items too, and must not take the place of the guest rule."""

    RELATIONS = {
        "labels": (Label, IssueLabel, "label"),
        "assignees": (None, IssueAssignee, "assignee"),
        "module": (Module, ModuleIssue, "module"),
        "cycle": (Cycle, CycleIssue, "cycle"),
    }

    @pytest.fixture
    def values(self, project, create_user):
        """Each person has one more work item that has a value of every relation."""
        guest = make_guest(project, 15)
        scope = {"project": project, "workspace": project.workspace}
        values = {}
        for name, (model, _, _) in self.RELATIONS.items():
            owner = {"owned_by": create_user} if model is Cycle else {}
            values[name] = model.objects.create(name=name, **owner, **scope) if model else create_user
        for user in (create_user, guest):
            issue = Issue.objects.create(name="With all", state=State.objects.get(project=project), **scope)
            Issue.objects.filter(id=issue.id).update(created_by=user)
            for name, (_, through, field) in self.RELATIONS.items():
                through.objects.create(issue=issue, **{field: values[name]}, **scope)
        return guest, values

    def totals(self, user, slug, **params):
        client = client_for(user)
        default = client.get(f"/api/workspaces/{slug}/default-analytics/", params)
        chart = client.get(
            f"/api/workspaces/{slug}/analytics/", {"x_axis": "state_id", "y_axis": "issue_count", **params}
        )
        assert (default.status_code, chart.status_code) == (200, 200)
        return default.data["total_issues"], chart.data["total"]

    @pytest.mark.parametrize("name", RELATIONS)
    def test_none(self, workspace, create_user, values, name):
        guest, _ = values
        assert self.totals(create_user, workspace.slug) == (4, 4)
        assert self.totals(create_user, workspace.slug, **{name: "None"}) == (2, 2)
        assert self.totals(guest, workspace.slug) == (2, 2)
        assert self.totals(guest, workspace.slug, **{name: "None"}) == (1, 1)

    @pytest.mark.parametrize("name", RELATIONS)
    def test_none_and_a_value(self, workspace, create_user, values, name):
        """Both conditions apply, as in the lists, and no work item meets both."""
        guest, ids = values
        for user in (create_user, guest):
            assert self.totals(user, workspace.slug, **{name: f"None,{ids[name].id}"}) == (0, 0)

    def test_with_the_epic_filter(self, workspace, create_user, values):
        """The epic filter selects ids as well: both apply, whatever comes first."""
        guest, _ = values
        for params in ({"labels": "None", "epic": "None"}, {"epic": "None", "labels": "None", "cycle": "None"}):
            assert self.totals(create_user, workspace.slug, **params) == (2, 2)
            assert self.totals(guest, workspace.slug, **params) == (1, 1)
        assert self.totals(create_user, workspace.slug, labels="None", epic=str(uuid4())) == (0, 0)
