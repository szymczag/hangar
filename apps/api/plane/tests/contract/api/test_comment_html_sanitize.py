# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The ``/api/v1/`` comment routes hand activity and webhook tasks the sanitized comment.

``issue_activity`` (the activity log) and ``model_activity`` (webhooks) receive the
values the serializer validated, never the raw request body, on create and update.
"""

import json
from unittest import mock

import pytest

from plane.db.models import Issue, IssueComment, Project, ProjectMember, State

UNSAFE = '<script>alert(1)</script><img src="x" onerror="alert(2)"><a href="javascript:alert(3)">x</a>'


def assert_clean(html, text):
    for marker in ("<script", "onerror", "javascript:"):
        assert marker not in html
    assert text in html


@pytest.fixture
def tasks():
    with (
        mock.patch("plane.api.views.issue.issue_activity") as issue_activity,
        mock.patch("plane.api.views.issue.model_activity") as model_activity,
    ):
        yield issue_activity, model_activity


@pytest.fixture
def issue(db, workspace, create_user):
    project = Project.objects.create(name="Board", identifier="BRD", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    state = State.objects.create(name="Todo", group="backlog", default=True, project=project, workspace=workspace)
    return Issue.objects.create(name="Item", project=project, workspace=workspace, state=state)


def comments_url(workspace, issue):
    return f"/api/v1/workspaces/{workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/comments/"


def sent_html(task):
    data = task.delay.call_args.kwargs["requested_data"]
    return (json.loads(data) if isinstance(data, str) else data)["comment_html"]


@pytest.mark.contract
@pytest.mark.django_db
class TestV1CommentHtmlSanitize:
    def test_create(self, api_key_client, workspace, issue, tasks):
        response = api_key_client.post(
            comments_url(workspace, issue), {"comment_html": f"<p>before</p>{UNSAFE}"}, format="json"
        )

        assert response.status_code == 201, response.data
        assert_clean(IssueComment.objects.get(id=response.data["id"]).comment_html, "before")
        for task in tasks:
            assert_clean(sent_html(task), "before")

    def test_update(self, api_key_client, workspace, issue, create_user, tasks):
        comment = IssueComment.objects.create(
            issue=issue, project=issue.project, workspace=workspace, comment_html="<p>before</p>", actor=create_user
        )

        response = api_key_client.patch(
            f"{comments_url(workspace, issue)}{comment.id}/", {"comment_html": f"<p>after</p>{UNSAFE}"}, format="json"
        )

        assert response.status_code == 200, response.data
        comment.refresh_from_db()
        assert_clean(comment.comment_html, "after")
        for task in tasks:
            assert_clean(sent_html(task), "after")

    def test_update_from_markdown(self, api_key_client, workspace, issue, create_user, tasks):
        comment = IssueComment.objects.create(
            issue=issue, project=issue.project, workspace=workspace, comment_html="<p>before</p>", actor=create_user
        )

        response = api_key_client.patch(
            f"{comments_url(workspace, issue)}{comment.id}/", {"comment_markdown": f"after\n\n{UNSAFE}"}, format="json"
        )

        assert response.status_code == 200, response.data
        # Raw HTML in markdown is rendered as escaped text, so no tag survives.
        for task in tasks:
            html = sent_html(task)
            assert "<script" not in html and "<img" not in html and "<a " not in html
            assert "<p>after</p>" in html
