# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""create_comment_reaction_activity skips a reaction removed before the task runs."""

import json

import pytest

from plane.bgtasks.issue_activities_task import create_comment_reaction_activity
from plane.db.models import CommentReaction, Issue, IssueComment, Project, ProjectMember

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("mock_celery")]


@pytest.fixture
def comment(db, workspace, create_user):
    project = Project.objects.create(name="Reactions", identifier="REA", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    issue = Issue.objects.create(name="Reacted", project=project, workspace=workspace)
    return IssueComment.objects.create(
        issue=issue, project=project, workspace=workspace, actor=create_user, comment_html="<p>hi</p>"
    )


def _record(comment, user):
    activities = []
    create_comment_reaction_activity(
        requested_data=json.dumps({"reaction": "128077"}),
        current_instance=None,
        issue_id=str(comment.issue_id),
        project_id=str(comment.project_id),
        workspace_id=str(comment.workspace_id),
        actor_id=str(user.id),
        issue_activities=activities,
        epoch=0,
    )
    return activities


@pytest.mark.django_db
def test_removed_reaction_records_nothing(comment, create_user):
    assert _record(comment, create_user) == []


@pytest.mark.django_db
def test_existing_reaction_is_recorded(comment, create_user):
    CommentReaction.objects.create(
        comment=comment, actor=create_user, reaction="128077", project=comment.project, workspace=comment.workspace
    )

    activities = _record(comment, create_user)

    assert [(a.field, a.new_value, a.issue_id) for a in activities] == [("reaction", "128077", comment.issue_id)]
