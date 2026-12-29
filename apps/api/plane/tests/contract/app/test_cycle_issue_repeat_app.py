# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""POST .../cycles/<cycle_id>/cycle-issues/ for a work item that is already in that cycle.

A client that never saw the answer to its first request sends it again. That succeeds and
changes nothing: no second row, no history entry, no webhook.
"""

import json
import threading
from unittest import mock

import pytest
from django.db import connection, transaction
from rest_framework.test import APIClient

from plane.db.models import Cycle, CycleIssue, Issue, Project, ProjectMember, State


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Cycles", identifier="CYC", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    return project


@pytest.fixture
def cycle(project, create_user):
    return Cycle.objects.create(name="Sprint", project=project, workspace=project.workspace, owned_by=create_user)


@pytest.fixture
def activity():
    # The history entry and the webhook both come from this task.
    with mock.patch("plane.app.views.cycle.issue.issue_activity") as task:
        yield task.delay


def _issue(project, name):
    return Issue.objects.create(name=name, project=project, workspace=project.workspace)


def _add(client, cycle, *issues):
    url = f"/api/workspaces/{cycle.workspace.slug}/projects/{cycle.project_id}/cycles/{cycle.id}/cycle-issues/"
    return client.post(url, {"issues": [str(issue.id) for issue in issues]}, format="json")


def _recorded(call):
    changes = json.loads(call.kwargs["current_instance"])
    created = [record["fields"]["issue"] for record in json.loads(changes["created_cycle_issues"])]
    return created, [record["issue_id"] for record in changes["updated_cycle_issues"]]


@pytest.mark.contract
@pytest.mark.django_db
class TestRepeatedAdd:
    def test_the_second_request_succeeds_and_changes_nothing(self, session_client, project, cycle, activity):
        issue = _issue(project, "Task")

        assert _add(session_client, cycle, issue).status_code == 201
        row = CycleIssue.objects.get(issue=issue)
        response = _add(session_client, cycle, issue)

        assert response.status_code == 201
        assert response.data == {"message": "success"}
        assert CycleIssue.objects.get(issue=issue).pk == row.pk
        assert activity.call_count == 1

    def test_only_what_changed_is_recorded(self, session_client, project, cycle, activity, create_user):
        there, new, elsewhere = (_issue(project, name) for name in ("There", "New", "Elsewhere"))
        other = Cycle.objects.create(name="Old", project=project, workspace=project.workspace, owned_by=create_user)
        CycleIssue.objects.create(issue=there, cycle=cycle, project=project, workspace=project.workspace)
        CycleIssue.objects.create(issue=elsewhere, cycle=other, project=project, workspace=project.workspace)

        assert _add(session_client, cycle, there, new, elsewhere).status_code == 201

        assert CycleIssue.objects.filter(cycle=cycle).count() == 3
        assert not CycleIssue.objects.filter(cycle=other).exists()
        assert activity.call_count == 1
        assert _recorded(activity.call_args) == ([str(new.id)], [str(elsewhere.id)])


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
def test_two_requests_at_once_add_it_once(project, cycle, activity, create_user):
    issue = _issue(project, "Task")
    client = APIClient()
    client.force_authenticate(user=create_user)
    answers = []

    def repeat():
        try:
            answers.append(_add(client, cycle, issue).status_code)
        finally:
            connection.close()

    # The first request has added the row and not committed yet.
    with transaction.atomic():
        Issue.objects.select_for_update(no_key=True).get(pk=issue.pk)
        CycleIssue.objects.create(issue=issue, cycle=cycle, project=project, workspace=project.workspace)
        thread = threading.Thread(target=repeat)
        thread.start()
        _wait_for_lock()
    thread.join(20)

    assert answers == [201]
    assert CycleIssue.objects.filter(issue=issue).count() == 1
    activity.assert_not_called()


def _wait_for_lock():
    for _ in range(200):
        with connection.cursor() as cursor:
            # A wait for a row names no database, so the process is found by the other locks it holds in this one.
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND pid IN (SELECT pid FROM pg_locks"
                " WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
            )
            if cursor.fetchone()[0]:
                return
        threading.Event().wait(0.05)
    raise AssertionError("the second request did not wait")
