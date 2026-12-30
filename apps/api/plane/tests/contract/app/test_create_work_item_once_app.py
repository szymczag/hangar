# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``idempotency_key``: attempts to create one work item leave one work item (#838).

The dialog cannot tell a refused create from one whose answer was lost, so it sends the
same key with every attempt. A repeat answers with the work item and announces nothing.
"""

import threading
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection
from rest_framework.test import APIClient

from plane.db.models import (
    Issue,
    IssueAssignee,
    IssueSequence,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.ext.models import (
    IssueProperty,
    IssuePropertyValue,
    TrainerProfile,
    WorkshopChecklistItem,
    WorkshopChecklistTemplate,
)
from plane.ext.services import ensure_project_system_types
from plane.ext.services.issue_types import ensure_project_workshop_type

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

TASKS = {
    "activity": "plane.bgtasks.issue_activities_task.issue_activity.delay",
    "webhook": "plane.bgtasks.webhook_task.model_activity.delay",
    "version": "plane.bgtasks.issue_description_version_task.issue_description_version_task.delay",
}


@pytest.fixture(autouse=True)
def tasks():
    """The background tasks, by name; none reaches a broker."""
    patches = {name: mock.patch(target) for name, target in TASKS.items()}
    with mock.patch("plane.db.mixins.soft_delete_related_objects"):
        yield SimpleNamespace(**{name: patch.start() for name, patch in patches.items()})
    for patch in patches.values():
        patch.stop()


def make_project(workspace, owner, identifier="ONE"):
    project = Project.objects.create(name=identifier, identifier=identifier, workspace=workspace, created_by=owner)
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    ensure_project_system_types(project)
    return project


@pytest.fixture
def project(workspace, create_user):
    return make_project(workspace, create_user)


def create(user, project, key=None, **body):
    client = APIClient()
    client.force_authenticate(user=user)
    if key is not None:
        body["idempotency_key"] = str(key)
    url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/"
    return client.post(url, {"name": "Item", **body}, format="json")


def announced(tasks):
    return tasks.activity.call_count, tasks.webhook.call_count, tasks.version.call_count


class TestRepeatedCreate:
    def test_answers_with_the_work_item_and_announces_nothing(self, project, create_user, tasks):
        key = uuid4()
        first = create(create_user, project, key, priority="high")
        before = announced(tasks)
        second = create(create_user, project, key, priority="high")

        assert (first.status_code, second.status_code) == (201, 200)
        assert "already_created" not in first.data
        assert second.data == {**first.data, "already_created": True}
        assert Issue.objects.filter(project=project).count() == 1
        assert announced(tasks) == before == (1, 1, 1)

    def test_changes_nothing_when_the_form_was_edited(self, project, create_user, tasks):
        """The dialog sends the changes as an edit, so that they are checked and recorded like one."""
        key = uuid4()
        create(create_user, project, key)
        # Not even checked: this one could not be created.
        second = create(create_user, project, key, name="", priority="high")

        assert second.status_code == 200
        assert (second.data["name"], second.data["priority"]) == ("Item", "none")
        assert announced(tasks) == (1, 1, 1)

    def test_a_refused_create_leaves_the_key_free(self, project, create_user):
        key = uuid4()
        assert create(create_user, project, key, name="").status_code == 400
        assert create(create_user, project, key).status_code == 201
        assert Issue.objects.filter(project=project).count() == 1

    def test_another_person_project_or_key_creates_another_one(self, workspace, project, create_user):
        key = uuid4()
        other = User.objects.create(email="other@hangar.test", username="other")
        WorkspaceMember.objects.create(workspace=workspace, member=other, role=15)
        ProjectMember.objects.create(project=project, member=other, workspace=workspace, role=15)
        second_project = make_project(workspace, create_user, "TWO")

        answers = [
            create(create_user, project, key),
            create(other, project, key),
            create(create_user, second_project, key),
            create(create_user, project, uuid4()),
        ]

        assert [answer.status_code for answer in answers] == [201] * 4
        assert len({answer.data["id"] for answer in answers}) == 4

    def test_without_a_key_every_request_creates(self, project, create_user):
        assert [create(create_user, project).status_code for _ in range(2)] == [201, 201]
        assert Issue.objects.filter(project=project).count() == 2

    @pytest.mark.parametrize("with_key", [False, True])
    def test_never_answers_an_empty_success(self, project, create_user, with_key):
        """A work item the project does not list has no create answer: an error, as without the key before."""
        answer = create(create_user, project, uuid4() if with_key else None, is_draft=True)
        assert answer.status_code == 500

    def test_a_key_that_is_no_uuid_is_refused(self, project, create_user):
        assert create(create_user, project, "again").status_code == 400
        assert not Issue.objects.filter(project=project).exists()

    @pytest.mark.parametrize("gone", ["deleted", "deleted and unlinked", "archived"])
    def test_says_when_the_work_item_is_gone(self, project, create_user, gone):
        key = uuid4()
        issue = Issue.objects.get(pk=create(create_user, project, key, name="Secret").data["id"])
        if gone == "archived":
            Issue.objects.filter(pk=issue.pk).update(archived_at="2026-12-30")
        else:
            issue.delete()
        if gone == "deleted and unlinked":
            # What the background task does after a deletion
            IssueSequence.objects.filter(issue_id=issue.pk).update(issue=None)

        answer = create(create_user, project, key)

        assert answer.status_code == 409
        assert set(answer.data) == {"error", "already_created"}
        assert "Secret" not in answer.data["error"]
        assert not Issue.issue_objects.filter(project=project).exists()

    def test_somebody_who_left_the_project_learns_nothing(self, project, create_user):
        key = uuid4()
        create(create_user, project, key)
        ProjectMember.objects.filter(project=project, member=create_user).update(is_active=False)
        WorkspaceMember.objects.filter(workspace=project.workspace, member=create_user).update(role=15)

        assert create(create_user, project, key).status_code == 403

    def test_the_public_api_takes_no_key(self, project, api_key_client):
        url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/"
        body = {"name": "Item", "idempotency_key": str(uuid4())}

        answers = [api_key_client.post(url, body, format="json") for _ in range(2)]

        assert [answer.status_code for answer in answers] == [201, 201]
        assert not any("key" in field for field in answers[0].data)
        assert Issue.objects.filter(project=project).count() == 2


class TestWhatComesWithTheWorkItem:
    def test_sub_work_items_are_copied_once(self, project, create_user, tasks):
        source = Issue.objects.create(name="Source", project=project, workspace=project.workspace)
        for name in ("One", "Two"):
            Issue.objects.create(name=name, parent=source, project=project, workspace=project.workspace)
        key = uuid4()

        first = create(create_user, project, key, copy_sub_items_from=str(source.id))
        before = announced(tasks)
        second = create(create_user, project, key, copy_sub_items_from=str(source.id))

        assert second.data["id"] == first.data["id"]
        assert second.data["sub_issues_count"] == 2
        assert Issue.objects.filter(parent_id=first.data["id"]).count() == 2
        assert announced(tasks) == before

    def test_a_workshop_gets_its_checklist_and_properties_once(self, workspace, project, create_user, settings):
        settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
        workshop = ensure_project_workshop_type(project)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Standard", is_default=True)
        for position, title in enumerate(("Prepare", "Feedback")):
            WorkshopChecklistItem.objects.create(template=template, position=position, title=title, offset_days=1)
        prop = IssueProperty.objects.create(
            workspace=workspace, issue_type=workshop, display_name="Room", property_type="text"
        )
        key = uuid4()
        body = {
            "type_id": str(workshop.id),
            "assignee_ids": [str(create_user.id)],
            "property_values": {str(prop.id): ["Blue"]},
        }

        first = create(create_user, project, key, **body)
        assert first.status_code == 201, first.data
        second = create(create_user, project, key, **body)

        assert first.data["checklist"]["created"] == 2
        assert second.status_code == 200
        assert Issue.objects.filter(parent_id=first.data["id"]).count() == 2
        assert IssuePropertyValue.objects.filter(issue_id=first.data["id"]).count() == 1
        assert IssueAssignee.objects.filter(issue_id=first.data["id"]).count() == 1
        assert Issue.objects.filter(project=project, type=workshop).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_requests_at_once_create_one(project, create_user, tasks):
    source = Issue.objects.create(name="Source", project=project, workspace=project.workspace)
    Issue.objects.create(name="Step", parent=source, project=project, workspace=project.workspace)
    key = uuid4()
    answers, together = [], threading.Barrier(2, timeout=20)

    from plane.app.serializers import IssueCreateSerializer

    save = IssueCreateSerializer.save

    def save_together(self, **kwargs):
        # Both have looked for the key and found nothing.
        together.wait()
        return save(self, **kwargs)

    def run():
        try:
            answers.append(create(create_user, project, key, copy_sub_items_from=str(source.id)))
        finally:
            connection.close()

    with mock.patch.object(IssueCreateSerializer, "save", save_together):
        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)

    assert sorted(answer.status_code for answer in answers) == [200, 201]
    assert len({answer.data["id"] for answer in answers}) == 1
    assert Issue.objects.filter(project=project, name="Item").count() == 1
    assert Issue.objects.filter(parent_id=answers[0].data["id"]).count() == 1
    # The work item and its one sub-work item, each once
    assert tasks.activity.call_count == 2
