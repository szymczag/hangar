# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every endpoint that creates a reaction stores only an emoji.

A reaction is the emoji's decimal Unicode code points joined by ``-``. Any
other value answers 400 and stores nothing: work item and comment reactions in
the app, and on a published board.
"""

from unittest import mock

import pytest
from rest_framework import status

from plane.db.models import (
    CommentReaction,
    DeployBoard,
    Issue,
    IssueComment,
    IssueReaction,
    Project,
    ProjectMember,
    State,
)

VALID = ["128077", "10084-65039", "128104-8205-128187"]
INVALID = ["like", "1f44d", "1114112", "55357", "<b>x</b>", "-".join(["128077"] * 17), ""]

ENDPOINTS = ["app_issue", "app_comment", "space_issue", "space_comment"]


@pytest.fixture(autouse=True)
def _no_side_effects(db):
    with (
        mock.patch("plane.app.views.issue.reaction.issue_activity"),
        mock.patch("plane.app.views.issue.reaction.base_host", return_value="http://testserver"),
        mock.patch("plane.app.views.issue.comment.issue_activity"),
        mock.patch("plane.app.views.issue.comment.base_host", return_value="http://testserver"),
        mock.patch("plane.space.views.issue.issue_activity"),
    ):
        yield


@pytest.fixture
def target(db, workspace, create_user):
    project = Project.objects.create(name="Reactions", identifier="RCT", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20, is_active=True)
    state = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    issue = Issue.objects.create(name="Item", workspace=workspace, project=project, state=state)
    comment = IssueComment.objects.create(
        issue=issue,
        project=project,
        workspace=workspace,
        comment_html="<p>c</p>",
        access="EXTERNAL",
        actor=create_user,
    )
    board = DeployBoard.objects.create(
        entity_name="project",
        entity_identifier=project.id,
        project=project,
        workspace=workspace,
        is_reactions_enabled=True,
    )
    return {"workspace": workspace, "project": project, "issue": issue, "comment": comment, "anchor": board.anchor}


def _post(client, endpoint, target, reaction):
    base = f"/api/workspaces/{target['workspace'].slug}/projects/{target['project'].id}"
    url = {
        "app_issue": f"{base}/issues/{target['issue'].id}/reactions/",
        "app_comment": f"{base}/comments/{target['comment'].id}/reactions/",
        "space_issue": f"/api/public/anchor/{target['anchor']}/issues/{target['issue'].id}/reactions/",
        "space_comment": f"/api/public/anchor/{target['anchor']}/comments/{target['comment'].id}/reactions/",
    }[endpoint]
    return client.post(url, {"reaction": reaction}, format="json")


def _stored(endpoint, target):
    if endpoint.endswith("_issue"):
        return list(IssueReaction.objects.filter(issue=target["issue"]).values_list("reaction", flat=True))
    return list(CommentReaction.objects.filter(comment=target["comment"]).values_list("reaction", flat=True))


@pytest.mark.contract
@pytest.mark.django_db
class TestReactionValue:
    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    @pytest.mark.parametrize("reaction", VALID)
    def test_an_emoji_is_stored(self, session_client, target, endpoint, reaction):
        response = _post(session_client, endpoint, target, reaction)

        assert response.status_code == status.HTTP_201_CREATED, response.content
        assert response.json()["reaction"] == reaction
        assert _stored(endpoint, target) == [reaction]

    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    @pytest.mark.parametrize("reaction", INVALID)
    def test_anything_else_is_refused(self, session_client, target, endpoint, reaction):
        response = _post(session_client, endpoint, target, reaction)

        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert "reaction" in response.json()
        assert _stored(endpoint, target) == []
