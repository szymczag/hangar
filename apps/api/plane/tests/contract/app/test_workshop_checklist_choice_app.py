# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The checklist a new Workshop starts with is the one that was chosen (#821).

`checklist_template_id` absent means the workspace's default, null means none
and an id means that template only, on every route that takes the field.
"""

import json
from datetime import timedelta
from unittest import mock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import APIToken, Issue, Project, ProjectMember, Workspace
from plane.ext.models import (
    TrainerProfile,
    TrainingEventOccurrence,
    WorkshopChecklistItem,
    WorkshopChecklistTemplate,
)
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.ext.services.workshop_properties import ensure_workshop_properties
from plane.tests.contract.app.test_training_import_app import _occurrence, _rule
from plane.tests.contract.app.test_workshop_rules_history_app import _client, _issue_url, _project
from plane.tests.factories import UserFactory

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

ONSITE = ["Book the room", "Print the handouts", "Send the invitation"]
# One title also stands in the default, and must still come from this template.
ONLINE = ["Open the meeting", "Send the invitation"]


def _template(workspace, name, titles, *, is_default=False, **item):
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name=name, is_default=is_default)
    for position, title in enumerate(titles):
        WorkshopChecklistItem.objects.create(
            template=template, position=position, title=title, offset_days=-7 + position, **item
        )
    return template


@pytest.fixture
def setup(settings, workspace, create_user):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
    settings.CALENDAR_TOKEN_ENCRYPTION_KEYS = (Fernet.generate_key().decode(),)
    project = _project(workspace, create_user)
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    client, csrf = _client(create_user)

    class Setup:
        onsite = _template(workspace, "On-site", ONSITE, is_default=True)
        online = _template(workspace, "Online", ONLINE)
        workshop_type = ensure_project_workshop_type(project)
        trainers = ensure_workshop_properties(workshop_type)["workshop_trainer"]

        def send(self, method, url, body):
            return getattr(client, method)(url, body, format="json", HTTP_X_CSRFTOKEN=csrf)

        def create(self, **fields):
            body = {
                "name": "NetSec",
                "type_id": str(self.workshop_type.id),
                "assignee_ids": [str(create_user.id)],
                **fields,
            }
            return self.send("post", _issue_url(project), body)

    Setup.project = project
    return Setup()


def _tasks(parent_id):
    return sorted(Issue.objects.filter(parent_id=parent_id).values_list("name", flat=True))


def _foreign_template(create_user):
    other = Workspace.objects.create(name="Other", slug="other-workspace", owner=create_user)
    return _template(other, "Foreign", ["Leak"])


@pytest.fixture(params=["unknown", "other workspace", "deleted", "not an id"])
def unusable_id(request, setup, create_user):
    if request.param == "other workspace":
        return str(_foreign_template(create_user).id)
    if request.param == "deleted":
        template_id = str(setup.online.id)
        setup.online.delete()
        return template_id
    return str(uuid4()) if request.param == "unknown" else "online"


class TestCreate:
    def test_a_chosen_checklist_gives_exactly_its_own_tasks(self, setup):
        response = setup.create(checklist_template_id=str(setup.online.id))

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _tasks(response.data["id"]) == ONLINE
        assert response.data["checklist"] == {"created": 2, "skipped_assignees": [], "failed": False, "due_today": 0}

    def test_null_gives_none(self, setup):
        response = setup.create(checklist_template_id=None)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _tasks(response.data["id"]) == []
        assert "checklist" not in response.data

    def test_without_the_field_the_default_is_used(self, setup):
        response = setup.create()

        assert _tasks(response.data["id"]) == ONSITE
        assert response.data["checklist"]["created"] == 3

    def test_a_template_that_cannot_be_used_creates_nothing(self, setup, unusable_id):
        response = setup.create(checklist_template_id=unusable_id)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.data) == ["checklist_template_id"]
        assert not Issue.objects.filter(project=setup.project).exists()

    def test_with_the_capacity_feature_off_nothing_is_added(self, setup, settings):
        settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = False

        named = setup.create(checklist_template_id=str(setup.online.id))
        assert named.status_code == status.HTTP_400_BAD_REQUEST
        assert list(named.data) == ["checklist_template_id"]

        created = setup.create()
        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert _tasks(created.data["id"]) == []
        assert "checklist" not in created.data

    def test_only_a_workshop_takes_one(self, setup):
        task, _ = ensure_project_system_types(setup.project)

        refused = setup.create(type_id=str(task.id), checklist_template_id=str(setup.online.id))
        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        assert list(refused.data) == ["checklist_template_id"]

        created = setup.create(type_id=str(task.id), checklist_template_id=None)
        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert "checklist" not in created.data

    def test_people_who_cannot_hold_work_here_are_named(self, setup, workspace):
        outsider = UserFactory(display_name="Robin Outside")
        template = _template(workspace, "With a person", ["Stream"], assignee_mode="fixed", assignee=outsider)

        response = setup.create(checklist_template_id=str(template.id))

        assert response.data["checklist"] == {
            "created": 1,
            "skipped_assignees": ["Robin Outside"],
            "failed": False,
            "due_today": 0,
        }

    def test_a_checklist_that_fails_is_reported_and_the_workshop_stays(self, setup):
        with mock.patch(
            "plane.ext.services.workshop_checklist.apply_checklist_template", side_effect=RuntimeError("boom")
        ):
            response = setup.create(checklist_template_id=str(setup.online.id))

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _tasks(response.data["id"]) == []
        assert response.data["checklist"] == {"created": 0, "skipped_assignees": [], "failed": True, "due_today": 0}


class TestCopy:
    @pytest.mark.parametrize("choice", ["chosen", "none"])
    def test_copied_sub_items_still_replace_the_checklist(self, setup, choice):
        source = setup.create(checklist_template_id=None).data["id"]
        Issue.objects.create(
            name="Own task", parent_id=source, project=setup.project, workspace=setup.project.workspace
        )

        response = setup.create(
            copy_sub_items_from=str(source),
            checklist_template_id=str(setup.online.id) if choice == "chosen" else None,
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _tasks(response.data["id"]) == ["Own task"]
        assert "checklist" not in response.data

    def test_with_nothing_to_copy_the_choice_counts(self, setup):
        source = setup.create(checklist_template_id=None).data["id"]
        response = setup.create(copy_sub_items_from=str(source), checklist_template_id=str(setup.online.id))
        assert _tasks(response.data["id"]) == ONLINE


class TestTypeChange:
    @pytest.fixture
    def task(self, setup, create_user):
        task_type, _ = ensure_project_system_types(setup.project)
        return Issue.objects.create(
            name="Task",
            project=setup.project,
            workspace=setup.project.workspace,
            type=task_type,
            created_by=create_user,
        )

    def _become_workshop(self, setup, task, create_user, **fields):
        body = {"type_id": str(setup.workshop_type.id), "assignee_ids": [str(create_user.id)], **fields}
        return setup.send("patch", _issue_url(setup.project, task), body)

    def test_the_choice_counts(self, setup, task, create_user):
        response = self._become_workshop(setup, task, create_user, checklist_template_id=str(setup.online.id))
        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        assert _tasks(task.id) == ONLINE

    def test_null_gives_none(self, setup, task, create_user):
        response = self._become_workshop(setup, task, create_user, checklist_template_id=None)
        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        assert _tasks(task.id) == []

    def test_an_unusable_template_changes_nothing(self, setup, task, create_user, unusable_id):
        response = self._become_workshop(setup, task, create_user, checklist_template_id=unusable_id)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        task.refresh_from_db()
        assert task.type_id != setup.workshop_type.id

    def test_an_edit_that_makes_no_workshop_cannot_choose_one(self, setup, create_user):
        workshop = Issue.objects.get(pk=setup.create(checklist_template_id=None).data["id"])
        response = setup.send(
            "patch", _issue_url(setup.project, workshop), {"checklist_template_id": str(setup.online.id)}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert _tasks(workshop.id) == []


class TestDraft:
    def test_moving_a_draft_to_the_project_takes_the_choice(self, setup, workspace, create_user):
        draft = setup.send(
            "post",
            f"/api/workspaces/{workspace.slug}/draft-issues/",
            {"name": "NetSec", "project_id": str(setup.project.id)},
        )
        assert draft.status_code == status.HTTP_201_CREATED, draft.data
        response = setup.send(
            "post",
            f"/api/workspaces/{workspace.slug}/draft-to-issue/{draft.data['id']}/",
            {
                "name": "NetSec",
                "type_id": str(setup.workshop_type.id),
                "assignee_ids": [str(create_user.id)],
                "checklist_template_id": str(setup.online.id),
            },
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _tasks(response.data["id"]) == ONLINE
        assert response.data["checklist"]["created"] == 2

    def test_a_draft_with_only_a_trainer_assigns_them_and_records_it(
        self, setup, workspace, create_user, django_capture_on_commit_callbacks
    ):
        draft = setup.send(
            "post",
            f"/api/workspaces/{workspace.slug}/draft-issues/",
            {"name": "NetSec", "project_id": str(setup.project.id)},
        )
        with (
            mock.patch("plane.app.views.workspace.draft.issue_activity.delay") as activity,
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = setup.send(
                "post",
                f"/api/workspaces/{workspace.slug}/draft-to-issue/{draft.data['id']}/",
                {
                    "name": "NetSec",
                    "type_id": str(setup.workshop_type.id),
                    "assignee_ids": [],
                    "property_values": {str(setup.trainers.id): [str(create_user.id)]},
                },
            )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        issue = Issue.objects.get(pk=response.data["id"])
        assert list(issue.issue_assignee.values_list("assignee_id", flat=True)) == [create_user.id]
        # The tasks of the checklist are recorded as well.
        created = next(c.kwargs for c in activity.call_args_list if c.kwargs["issue_id"] == str(issue.id))
        assert created["type"] == "issue.activity.created"
        assert json.loads(created["requested_data"])["assignee_ids"] == [str(create_user.id)]


class TestImport:
    @pytest.fixture
    def training(self, setup, workspace, create_user):
        occurrence = _occurrence(workspace, create_user, _rule(workspace))

        def run(**fields):
            return setup.send(
                "post",
                f"/api/workspaces/{workspace.slug}/capacity/training-imports/",
                {"project_id": str(setup.project.id), "occurrence_ids": [str(occurrence.id)], **fields},
            )

        return run

    def test_the_chosen_checklist(self, setup, training):
        response = training(checklist_template_id=str(setup.online.id))
        assert response.status_code == status.HTTP_201_CREATED, response.data
        [created] = response.data["created"]
        assert _tasks(created["issue_id"]) == ONLINE
        assert created["checklist"] == {"created": 2, "skipped_assignees": [], "failed": False, "due_today": 0}

    def test_tasks_whose_day_has_passed_are_counted(self, setup, training):
        setup.online.items.update(offset_days=-30)
        TrainingEventOccurrence.objects.update(
            starts_at=timezone.now() + timedelta(days=3), ends_at=timezone.now() + timedelta(days=3, hours=4)
        )
        [created] = training(checklist_template_id=str(setup.online.id)).data["created"]
        assert created["checklist"]["due_today"] == 2

    def test_none(self, training):
        [created] = training(checklist_template_id=None).data["created"]
        assert _tasks(created["issue_id"]) == []
        assert created["checklist"] is None

    def test_the_default(self, training):
        [created] = training().data["created"]
        assert _tasks(created["issue_id"]) == ONSITE

    def test_an_unusable_template_imports_nothing(self, setup, training, unusable_id):
        response = training(checklist_template_id=unusable_id)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "checklist_template_not_found"
        assert not Issue.objects.filter(project=setup.project).exists()


def test_the_public_api_ignores_the_field_and_uses_the_default(setup, workspace, create_user):
    token = APIToken.objects.create(user=create_user, label="Choice", token="workshop-checklist-choice-token")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    response = client.post(
        f"/api/v1/workspaces/{workspace.slug}/projects/{setup.project.id}/work-items/",
        {
            "name": "Workshop",
            "type_id": str(setup.workshop_type.id),
            "assignees": [str(create_user.id)],
            "checklist_template_id": str(setup.online.id),
        },
        format="json",
    )
    assert response.status_code == status.HTTP_201_CREATED, response.data
    assert _tasks(response.data["id"]) == ONSITE


class TestNamingATrainer:
    """Filling in only "Trainers" is enough: naming a trainer assigns them."""

    def _create(self, setup, *people, **fields):
        return setup.create(
            assignee_ids=[], property_values={str(setup.trainers.id): [str(user.id) for user in people]}, **fields
        )

    def test_the_named_trainer_becomes_the_assignee(self, setup, create_user, workspace):
        # Not the project's default assignee, who may be nobody's trainer.
        manager = UserFactory()
        ProjectMember.objects.create(project=setup.project, member=manager, workspace=workspace, role=20)
        Project.objects.filter(pk=setup.project.pk).update(default_assignee=manager)

        with mock.patch("plane.app.views.issue.base.issue_activity.delay") as activity:
            response = self._create(setup, create_user)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["assignee_ids"] == [create_user.id]
        # The history, the subscription and the notification read it from here.
        assert json.loads(activity.call_args.kwargs["requested_data"])["assignee_ids"] == [str(create_user.id)]

    def test_nobody_named_is_still_refused(self, setup):
        response = self._create(setup)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"assignees": ["A Workshop requires at least one trainer."]}

    def test_a_named_person_must_be_an_active_trainer_in_the_project(self, setup, workspace):
        member, outsider = UserFactory(), UserFactory()
        ProjectMember.objects.create(project=setup.project, member=member, workspace=workspace, role=15)
        TrainerProfile.objects.create(workspace=workspace, user=outsider)

        for person in (member, outsider):
            response = self._create(setup, person)
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert list(response.data) == ["assignees"]
        assert not Issue.objects.filter(project=setup.project).exists()

    @pytest.mark.parametrize("membership", [{"role": 5}, {"role": 15, "is_active": False}], ids=["guest", "removed"])
    def test_an_active_trainer_who_cannot_hold_work_here_is_not_assigned(self, setup, workspace, membership):
        trainer = UserFactory()
        TrainerProfile.objects.create(workspace=workspace, user=trainer)
        ProjectMember.objects.create(project=setup.project, member=trainer, workspace=workspace, **membership)

        response = self._create(setup, trainer)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.data) == ["assignees"]
        assert not Issue.objects.filter(project=setup.project).exists()

    def test_it_is_not_enough_when_a_work_item_becomes_a_workshop(self, setup, create_user):
        task_type, _ = ensure_project_system_types(setup.project)
        task = Issue.objects.create(
            name="Task",
            project=setup.project,
            workspace=setup.project.workspace,
            type=task_type,
            created_by=create_user,
        )
        response = setup.send(
            "patch",
            _issue_url(setup.project, task),
            {
                "type_id": str(setup.workshop_type.id),
                "property_values": {str(setup.trainers.id): [str(create_user.id)]},
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.data) == ["assignees"]
        task.refresh_from_db()
        assert task.type_id == task_type.id

    @pytest.mark.parametrize("value", [["not-an-id"], "text", {"a": 1}, [None], [1]])
    def test_a_malformed_value_is_refused(self, setup, value):
        response = setup.create(assignee_ids=[], property_values={str(setup.trainers.id): value})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
