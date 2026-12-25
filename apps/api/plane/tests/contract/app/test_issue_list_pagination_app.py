# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item lists read one page, not the whole project (#700)."""

import re
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Issue,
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

BASE = "/api/workspaces/{slug}/projects/{project_id}"
TOTAL = 7


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Paging", identifier="PGN", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    return project


@pytest.fixture
def issues(project, workspace, create_user):
    created = []
    for index in range(TOTAL):
        issue = Issue(name=f"Item {index}", project=project, workspace=workspace, description_html="<p>Body</p>")
        issue.save(created_by_id=create_user.id)
        created.append(issue)
    # Every item shares one timestamp, so only a tie-break can keep pages apart.
    Issue.objects.filter(project=project).update(created_at=timezone.now() - timedelta(days=1))
    return created


@pytest.fixture
def labels(project, workspace, issues):
    """Two labels; the first three items carry both, the fourth only one."""
    first, second = (Label.objects.create(name=name, project=project, workspace=workspace) for name in ("a", "b"))
    for issue in issues[:3]:
        for label in (first, second):
            IssueLabel.objects.create(issue=issue, label=label, project=project, workspace=workspace)
    IssueLabel.objects.create(issue=issues[3], label=first, project=project, workspace=workspace)
    return first, second


def get(client, workspace, project, path="issues", per_page=3, page=0, **params):
    response = client.get(
        f"{BASE.format(slug=workspace.slug, project_id=project.id)}/{path}/",
        {"per_page": per_page, "cursor": f"{per_page}:{page}:0", **params},
    )
    assert response.status_code == 200, response.data
    return response.data


def ids(body):
    return [str(row["id"]) for row in body["results"]]


@pytest.mark.contract
class TestIssueListPagination:
    @pytest.mark.parametrize("path", ["issues", "issues-detail"])
    def test_descriptions_are_read_for_one_page_only(self, session_client, workspace, project, issues, path):
        with CaptureQueriesContext(connection) as queries:
            get(session_client, workspace, project, path)

        whole_project = [
            query["sql"]
            for query in queries.captured_queries
            if "description_html" in query["sql"]
            and 'FROM "issues"' in query["sql"]
            and not re.search(r'LIMIT \d+( OFFSET \d+)?$|"issues"\."id" IN \(', query["sql"])
        ]
        assert whole_project == []

    def test_annotations_are_computed_for_one_page_only(self, session_client, workspace, project, issues):
        with CaptureQueriesContext(connection) as queries:
            get(session_client, workspace, project)

        annotated = [query["sql"] for query in queries.captured_queries if '"sub_issues_count"' in query["sql"]]
        assert annotated
        assert all(re.search(r'"issues"\."id" IN \(', sql) for sql in annotated)

    @pytest.mark.parametrize("path", ["issues", "issues-detail"])
    @pytest.mark.parametrize("order_by", ["-created_at", "created_at", "priority", "state__group", "labels__name"])
    def test_equal_sort_values_give_stable_complete_pages(
        self, session_client, workspace, project, issues, labels, path, order_by
    ):
        if path == "issues-detail":
            # Only the project list has a tie-break; here just the page metadata is fixed.
            body = get(session_client, workspace, project, path, order_by=order_by)
            assert (body["total_count"], body["total_pages"], len(body["results"])) == (TOTAL, 3, 3)
            return

        pages = [get(session_client, workspace, project, path, page=page, order_by=order_by) for page in range(3)]

        assert [len(page["results"]) for page in pages] == [3, 3, 1]
        assert {row for page in pages for row in ids(page)} == {str(issue.id) for issue in issues}
        assert [page["next_page_results"] for page in pages] == [True, True, False]
        assert [page["prev_page_results"] for page in pages] == [False, True, True]
        assert {(page["total_count"], page["total_pages"]) for page in pages} == {(TOTAL, 3)}
        if order_by != "labels__name":
            assert [row for page in pages for row in ids(page)] == sorted(str(issue.id) for issue in issues)

    def test_last_page_that_is_exactly_full_has_no_next_page(self, session_client, workspace, project, issues):
        body = get(session_client, workspace, project, per_page=TOTAL)

        assert len(body["results"]) == TOTAL
        assert body["next_page_results"] is False

    @pytest.mark.parametrize("path", ["issues", "issues-detail"])
    def test_empty_results(self, session_client, workspace, project, issues, path):
        past_the_end = get(session_client, workspace, project, path, page=9)
        no_match = get(session_client, workspace, project, path, labels=str(uuid4()))

        assert (past_the_end["results"], past_the_end["total_count"]) == ([], TOTAL)
        assert (no_match["results"], no_match["total_count"], no_match["total_pages"]) == ([], 0, 0)
        assert past_the_end["next_page_results"] is no_match["next_page_results"] is False

    def test_item_matching_several_labels_is_listed_and_counted_once(
        self, session_client, workspace, project, issues, labels
    ):
        body = get(session_client, workspace, project, labels=",".join(str(label.id) for label in labels))
        rest = get(session_client, workspace, project, page=1, labels=",".join(str(label.id) for label in labels))

        assert body["total_count"] == 4
        assert sorted(ids(body) + ids(rest)) == sorted(str(issue.id) for issue in issues[:4])

    @pytest.mark.parametrize("path", ["issues", "issues-detail"])
    def test_restricted_guest_counts_only_own_items(self, workspace, project, issues, path):
        guest = User.objects.create(email="guest-page@example.com", username="guest-page")
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
        ProjectMember.objects.create(project=project, member=guest, workspace=workspace, role=5)
        Issue.objects.filter(id__in=[issue.id for issue in issues[:4]]).update(created_by=guest)
        client = APIClient()
        client.force_authenticate(user=guest)

        body = get(client, workspace, project, path)

        assert (body["total_count"], len(body["results"]), body["next_page_results"]) == (4, 3, True)
        assert set(ids(body)) <= {str(issue.id) for issue in issues[:4]}


@pytest.mark.contract
def test_public_api_ordered_by_module_keeps_the_page_size(api_key_client, workspace, project, issues):
    """The public list joins modules into its ordering, so it must not read ids first."""
    for index in range(3):
        module = Module.objects.create(name=f"Module {index}", project=project, workspace=workspace)
        for issue in issues:
            ModuleIssue.objects.create(issue=issue, module=module, project=project, workspace=workspace)

    response = api_key_client.get(
        f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/",
        {"per_page": 3, "order_by": "issue_module__module__name"},
    )

    assert response.status_code == 200, response.data
    assert len(response.data["results"]) == 3
    assert response.data["total_count"] == TOTAL
