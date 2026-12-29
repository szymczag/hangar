# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""POST .../issues/<issue_id>/modules/ naming a module the work item is already in.

A client that never saw the answer to its first request sends it again. That succeeds and
changes nothing: no second row, no history entry, no webhook.
"""

import json
import threading
from unittest import mock

import pytest
from django.db import connection, transaction
from rest_framework.test import APIClient

from plane.db.models import Issue, Module, ModuleIssue, Project, ProjectMember, State


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Modules", identifier="MOD", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    return project


@pytest.fixture
def issue(project):
    return Issue.objects.create(name="Task", project=project, workspace=project.workspace)


@pytest.fixture
def activity():
    # The history entry and the webhook both come from this task.
    with mock.patch("plane.app.views.module.issue.issue_activity") as task:
        yield task.delay


def _module(project, name):
    return Module.objects.create(name=name, project=project, workspace=project.workspace)


def _add(client, issue, *modules):
    url = f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/modules/"
    return client.post(url, {"modules": [str(module.id) for module in modules], "removed_modules": []}, format="json")


def _recorded(activity):
    return [
        (call.kwargs["type"], json.loads(call.kwargs["requested_data"])["module_id"])
        for call in activity.call_args_list
    ]


@pytest.mark.contract
@pytest.mark.django_db
class TestRepeatedAdd:
    def test_the_second_request_succeeds_and_changes_nothing(self, session_client, project, issue, activity):
        module = _module(project, "Module")

        assert _add(session_client, issue, module).status_code == 201
        row = ModuleIssue.objects.get(issue=issue)
        response = _add(session_client, issue, module)

        assert response.status_code == 201
        assert response.data == {"message": "success"}
        assert ModuleIssue.objects.get(issue=issue).pk == row.pk
        assert _recorded(activity) == [("module.activity.created", str(module.id))]

    def test_only_what_changed_is_recorded(self, session_client, project, issue, activity):
        there, new, left = (_module(project, name) for name in ("There", "New", "Left"))
        ModuleIssue.objects.create(issue=issue, module=there, project=project, workspace=project.workspace)
        # A module it was taken out of before counts as new.
        ModuleIssue.objects.create(issue=issue, module=left, project=project, workspace=project.workspace).delete()

        assert _add(session_client, issue, there, new, left).status_code == 201

        assert ModuleIssue.objects.filter(issue=issue).count() == 3
        assert sorted(_recorded(activity)) == sorted(
            ("module.activity.created", str(module.id)) for module in (new, left)
        )


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
def test_two_requests_at_once_add_it_once(project, issue, activity, create_user):
    module = _module(project, "Module")
    client = APIClient()
    client.force_authenticate(user=create_user)
    answers = []

    def repeat():
        try:
            answers.append(_add(client, issue, module).status_code)
        finally:
            connection.close()

    # The first request has added the row and not committed yet.
    with transaction.atomic():
        ModuleIssue.objects.create(issue=issue, module=module, project=project, workspace=project.workspace)
        thread = threading.Thread(target=repeat)
        thread.start()
        _wait_for_lock()
    thread.join(20)

    assert answers == [201]
    assert ModuleIssue.objects.filter(issue=issue).count() == 1
    activity.assert_not_called()


def _wait_for_lock():
    for _ in range(200):
        with connection.cursor() as cursor:
            # A wait for another transaction names no database, so the process is found by its other locks in this one.
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND pid IN (SELECT pid FROM pg_locks"
                " WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
            )
            if cursor.fetchone()[0]:
                return
        threading.Event().wait(0.05)
    raise AssertionError("the second request did not wait")
