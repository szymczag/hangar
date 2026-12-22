# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import importlib
import json
from datetime import date, datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace

import pytest
from django.db import connection
from django.apps import apps as django_apps
from django.db import models
from django.db.migrations.state import ProjectState

from plane.bgtasks.issue_activities_task import update_workshop_schedule_activity
from plane.db.models import Issue, Project, State
from plane.ext.models import TrainerProfile, WorkshopChecklistOrigin, WorkshopSchedule
from plane.ext.services import WorkItemInvariantError, validate_workshop_rules
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.ext.services.workshop_checklist import mark_due_dates_manual
from plane.ext.services.workshop_schedule import describe_sessions


def _activity(old, new):
    rows = []
    update_workshop_schedule_activity(
        requested_data=json.dumps({"sessions": new}),
        current_instance=json.dumps({"sessions": old}),
        issue_id=None,
        project_id=None,
        actor_id=None,
        workspace_id=None,
        issue_activities=rows,
        epoch=0,
    )
    return [(row.field, row.verb, row.old_value, row.new_value) for row in rows]


@pytest.mark.unit
def test_the_activity_says_scheduled_rescheduled_or_removed():
    assert _activity("", "A") == [("workshop_schedule", "created", "", "A")]
    assert _activity("A", "B") == [("workshop_schedule", "updated", "A", "B")]
    assert _activity("B", "") == [("workshop_schedule", "deleted", "B", "")]
    assert _activity("B", "B") == []


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Training", identifier="TRN", workspace=workspace, created_by=create_user, timezone="Europe/Warsaw"
    )
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    return project


def _issue(project, issue_type, **extra):
    return Issue.objects.create(name="Item", project=project, workspace=project.workspace, type=issue_type, **extra)


@pytest.mark.unit
@pytest.mark.django_db
def test_a_session_past_midnight_names_both_days(project):
    issue = _issue(project, ensure_project_workshop_type(project))
    start = datetime(2027, 1, 12, 20, 0, tzinfo=dt_timezone.utc)
    sessions = [
        SimpleNamespace(starts_at=start + timedelta(days=1), ends_at=start + timedelta(days=1, hours=1)),
        SimpleNamespace(starts_at=start, ends_at=start + timedelta(hours=4)),
    ]

    assert describe_sessions(issue, sessions) == (
        "2027-01-12 21:00 – 2027-01-13 01:00, 2027-01-13 21:00–22:00 (Europe/Warsaw)"
    )
    assert describe_sessions(issue, []) == ""


@pytest.mark.unit
@pytest.mark.django_db
class TestValidateWorkshopRules:
    def test_a_new_workshop_needs_an_active_trainer(self, project, create_user):
        workshop = ensure_project_workshop_type(project)
        with pytest.raises(WorkItemInvariantError) as missing:
            validate_workshop_rules(
                instance=None, issue_type=workshop, assignee_ids=None, workspace_id=project.workspace_id
            )
        with pytest.raises(WorkItemInvariantError) as untrained:
            validate_workshop_rules(
                instance=None, issue_type=workshop, assignee_ids=[create_user.id], workspace_id=project.workspace_id
            )
        TrainerProfile.objects.create(workspace=project.workspace, user=create_user)

        validate_workshop_rules(
            instance=None, issue_type=workshop, assignee_ids=[create_user.id], workspace_id=project.workspace_id
        )
        assert (missing.value.field, missing.value.message) == (
            "assignees",
            "A Workshop requires at least one trainer.",
        )
        assert (untrained.value.field, untrained.value.message) == (
            "assignees",
            "Workshop assignees must be active trainers.",
        )

    def test_an_unrelated_edit_of_a_workshop_is_not_checked(self, project):
        workshop = ensure_project_workshop_type(project)
        issue = _issue(project, workshop)

        validate_workshop_rules(
            instance=issue, issue_type=workshop, assignee_ids=None, workspace_id=project.workspace_id
        )

    def test_a_scheduled_workshop_keeps_its_type(self, project):
        task_type, _ = ensure_project_system_types(project)
        issue = _issue(project, ensure_project_workshop_type(project))
        start = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)
        WorkshopSchedule.objects.create(issue=issue, starts_at=start, ends_at=start + timedelta(hours=2))

        with pytest.raises(WorkItemInvariantError) as refused:
            validate_workshop_rules(
                instance=issue, issue_type=task_type, assignee_ids=None, workspace_id=project.workspace_id
            )

        assert (refused.value.field, refused.value.message) == (
            "type_id",
            "Remove the workshop schedule before changing its type.",
        )


@pytest.mark.unit
@pytest.mark.django_db
def test_the_migration_marks_only_undated_subtasks_as_the_checklist_s(project):
    migration = importlib.import_module("plane.ext.migrations.0040_checklist_due_date_source")
    task_type, _ = ensure_project_system_types(project)
    undated = _issue(project, task_type)
    dated = _issue(project, task_type, target_date=date(2027, 1, 5))
    for issue in (undated, dated):
        WorkshopChecklistOrigin.objects.create(
            issue=issue, workspace=project.workspace, offset_days=-7, due_date_source="manual"
        )

    with connection.cursor() as cursor:
        cursor.execute(migration.MARK_UNDATED_AS_SYSTEM)

    assert WorkshopChecklistOrigin.objects.get(issue=undated).due_date_source == "system"
    assert WorkshopChecklistOrigin.objects.get(issue=dated).due_date_source == "manual"


@pytest.mark.unit
@pytest.mark.django_db
def test_a_row_written_by_the_previous_release_reads_as_manual(project):
    """Rolling back to 0.9.9 swaps images only: its code inserts origins
    without `due_date_source`, so the database must supply the default.

    The column is put back as 0040 left it, with no default, and 0041 is then
    applied to it, so this checks the migration and not only the model.
    """
    task_type, _ = ensure_project_system_types(project)
    issue = _issue(project, task_type)
    # The tests build their schema from the models, without migrations, so the
    # state 0041 starts from is the model's with the field as 0040 declared it.
    (operation,) = importlib.import_module(
        "plane.ext.migrations.0041_checklist_due_date_source_db_default"
    ).Migration.operations
    before = ProjectState.from_apps(django_apps)
    model_state = before.models["ext", "workshopchecklistorigin"]
    model_state.fields["due_date_source"] = models.CharField(
        max_length=10, choices=WorkshopChecklistOrigin.DueDateSource.choices, default="manual"
    )
    after = before.clone()
    operation.state_forwards("ext", after)
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE ext_workshop_checklist_origins ALTER COLUMN due_date_source DROP DEFAULT")

    with connection.schema_editor() as editor:
        operation.database_forwards("ext", editor, before, after)

    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO ext_workshop_checklist_origins"
            " (id, created_at, updated_at, issue_id, workspace_id, offset_days)"
            " VALUES (gen_random_uuid(), now(), now(), %s, %s, -7)",
            [issue.id, project.workspace_id],
        )

    assert WorkshopChecklistOrigin.objects.get(issue=issue).due_date_source == "manual"


@pytest.mark.unit
@pytest.mark.django_db
def test_a_hand_set_date_is_marked_manual(project):
    task_type, _ = ensure_project_system_types(project)
    issue = _issue(project, task_type)
    WorkshopChecklistOrigin.objects.create(
        issue=issue, workspace=project.workspace, offset_days=-7, due_date_source="system"
    )

    assert mark_due_dates_manual([issue.id]) == 1
    assert WorkshopChecklistOrigin.objects.get(issue=issue).due_date_source == "manual"
