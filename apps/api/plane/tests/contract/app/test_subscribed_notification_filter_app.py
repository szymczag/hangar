# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Which work items the "subscribed" notification filter covers.

Creating a work item or being assigned to it also subscribes the person, and
both have a filter of their own. "Subscribed" is for the rest: work items the
person follows without having created them or being assigned to them now.
"""

import uuid

import pytest
from rest_framework import status

from plane.db.models import (
    Issue,
    IssueAssignee,
    IssueSubscriber,
    Notification,
    Project,
    ProjectMember,
    State,
    User,
)

ADMIN = 20


@pytest.fixture
def colleague(db):
    return User.objects.create(email="colleague@corp.com", username=uuid.uuid4().hex)


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="Project", identifier="PRJ", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=ADMIN)
    State.objects.create(name="Todo", project=project, workspace=workspace, group="unstarted", default=True)
    return project


def _notified_issue(project, receiver, creator, assignee=None):
    """A work item the receiver is subscribed to, with one notification about it."""
    issue = Issue(name="Work item", project=project, workspace=project.workspace)
    issue.save(created_by_id=creator.id)
    IssueSubscriber.objects.create(issue=issue, project=project, subscriber=receiver)
    if assignee:
        IssueAssignee.objects.create(issue=issue, project=project, assignee=assignee)
    Notification.objects.create(
        workspace=project.workspace,
        project=project,
        receiver=receiver,
        entity_identifier=issue.id,
        entity_name="issue",
        sender="in_app:issue_activities:subscribed",
        title="updated the priority",
    )
    return issue


def _listed(client, project, type):
    response = client.get(f"/api/workspaces/{project.workspace.slug}/users/notifications/", {"type": type})
    assert response.status_code == status.HTTP_200_OK
    return sorted(str(row["entity_identifier"]) for row in response.data)


def _ids(*issues):
    return sorted(str(issue.id) for issue in issues)


@pytest.mark.contract
@pytest.mark.django_db
class TestSubscribedNotificationFilter:
    def test_it_leaves_out_assigned_and_created_work_items(self, session_client, project, create_user, colleague):
        subscribed = _notified_issue(project, create_user, creator=colleague)
        assigned = _notified_issue(project, create_user, creator=colleague, assignee=create_user)
        created = _notified_issue(project, create_user, creator=create_user)

        assert _listed(session_client, project, "subscribed") == _ids(subscribed)
        assert _listed(session_client, project, "assigned") == _ids(assigned)
        assert _listed(session_client, project, "created") == _ids(created)
        assert _listed(session_client, project, "subscribed,assigned") == _ids(subscribed, assigned)

    def test_it_keeps_a_work_item_assigned_to_somebody_else(self, session_client, project, create_user, colleague):
        issue = _notified_issue(project, create_user, creator=colleague, assignee=colleague)

        assert _listed(session_client, project, "subscribed") == _ids(issue)

    def test_an_unassigned_person_sees_the_work_item_again(self, session_client, project, create_user, colleague):
        """Unassigning only marks the assignment as deleted; the row stays."""
        issue = _notified_issue(project, create_user, creator=colleague, assignee=create_user)
        assert _listed(session_client, project, "subscribed") == []

        IssueAssignee.objects.filter(issue=issue, assignee=create_user).delete()

        assert IssueAssignee.all_objects.filter(issue=issue, assignee=create_user).exists()
        assert _listed(session_client, project, "subscribed") == _ids(issue)
        assert _listed(session_client, project, "assigned") == []
