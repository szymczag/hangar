# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Workshop rules on every route, schedule history, and the checklist's dates.

- The Workshop rules (an active trainer assigned; no type change while
  scheduled) hold in the app API as they do in the public API.
- Changing or removing a Workshop's sessions is recorded in its history, and so
  is every checklist due date that moves with it.
- Rescheduling moves only the dates the checklist set, counted from the earliest
  session in the project's time zone; a date set by hand stays.
- Every route that makes a Workshop applies the default checklist, once.
"""

import json
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import APIToken, Issue, IssueActivity, IssueAssignee, Project, ProjectMember, State
from plane.ext.models import (
    TrainerProfile,
    WorkshopChecklistItem,
    WorkshopChecklistOrigin,
    WorkshopChecklistTemplate,
)
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.tests.factories import UserFactory

# A Tuesday morning in Warsaw, a month out.
FIRST = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)


def _client(user):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    return client, client.get("/auth/get-csrf-token/").data["csrf_token"]


def _project(workspace, owner, *, zone="UTC"):
    project = Project.objects.create(
        name="Training", identifier="TRN", workspace=workspace, created_by=owner, timezone=zone
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    ensure_project_workshop_type(project)
    return project


def _workshop(project, owner, *, assignees=()):
    issue = Issue.objects.create(
        name="NetSec workshop",
        project=project,
        workspace=project.workspace,
        type=ensure_project_workshop_type(project),
        created_by=owner,
    )
    for assignee in assignees:
        IssueAssignee.objects.create(issue=issue, assignee=assignee, project=project, workspace=project.workspace)
    return issue


def _default_template(workspace, items=(("Prepare materials", -7), ("Collect feedback", 1))):
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Standard", is_default=True)
    for position, (title, offset) in enumerate(items):
        WorkshopChecklistItem.objects.create(template=template, position=position, title=title, offset_days=offset)
    return template


def _session(starts_at, user, hours=4, **extra):
    return {
        "starts_at": starts_at.isoformat(),
        "ends_at": (starts_at + timedelta(hours=hours)).isoformat(),
        "trainer_ids": [str(user.id)],
        **extra,
    }


def _schedule_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/{issue.id}/workshop-schedule/"


def _issue_url(project, issue=None):
    base = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/"
    return f"{base}{issue.id}/" if issue else base


def _issue_row_locks(queries):
    """The row locks taken on work items: SELECT ... FROM "issues" ... FOR [NO KEY] UPDATE."""
    return [
        query["sql"]
        for query in queries
        if 'FROM "issues"' in query["sql"] and ("FOR UPDATE" in query["sql"] or "FOR NO KEY UPDATE" in query["sql"])
    ]


@pytest.fixture(autouse=True)
def clock():
    """Before every date these tests use: a due date that has passed would become today."""
    # Loaded before the clock stops: some client libraries subclass datetime when imported.
    import plane.urls  # noqa: F401

    with freeze_time("2026-12-01T10:00:00Z", tick=True):
        yield


@pytest.fixture
def enabled(settings):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
    return settings


@pytest.fixture
def run_activity(django_capture_on_commit_callbacks):
    """Run the activity task in-process, so its rows can be read back.

    The task is called directly instead of queued; the notification it would
    queue is left out, it has its own test below.
    """

    def run(callable_, *args, **kwargs):
        with (
            mock.patch.object(issue_activity, "delay", side_effect=lambda **task: issue_activity(**task)),
            mock.patch("plane.bgtasks.issue_activities_task.notifications"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            return callable_(*args, **kwargs)

    return run


# --- Workshop rules in the app API ------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestWorkshopRulesInTheAppApi:
    def test_a_workshop_cannot_be_created_without_a_trainer(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        client, csrf = _client(create_user)

        response = client.post(
            _issue_url(project),
            {"name": "Workshop", "type_id": str(ensure_project_workshop_type(project).id)},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"assignees": ["A Workshop requires at least one trainer."]}
        assert not Issue.objects.filter(project=project, name="Workshop").exists()

    def test_a_workshop_assignee_must_be_an_active_trainer(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        client, csrf = _client(create_user)

        response = client.post(
            _issue_url(project),
            {
                "name": "Workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                "assignee_ids": [str(create_user.id)],
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"assignees": ["Workshop assignees must be active trainers."]}

    def test_an_active_trainer_may_be_given_a_workshop(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        client, csrf = _client(create_user)

        response = client.post(
            _issue_url(project),
            {
                "name": "Workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                "assignee_ids": [str(create_user.id)],
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data

    def test_replacing_the_trainer_with_someone_else_is_refused(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        colleague = UserFactory()
        ProjectMember.objects.create(project=project, member=colleague, workspace=workspace, role=15)
        issue = _workshop(project, create_user, assignees=[create_user])
        client, csrf = _client(create_user)

        response = client.patch(
            _issue_url(project, issue), {"assignee_ids": [str(colleague.id)]}, format="json", HTTP_X_CSRFTOKEN=csrf
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"assignees": ["Workshop assignees must be active trainers."]}

    def test_a_scheduled_workshop_keeps_its_type(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user, assignees=[create_user])
        client, csrf = _client(create_user)
        client.put(
            _schedule_url(project, issue),
            {"sessions": [_session(FIRST, create_user)]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        task_type, _ = ensure_project_system_types(project)

        response = client.patch(
            _issue_url(project, issue), {"type_id": str(task_type.id)}, format="json", HTTP_X_CSRFTOKEN=csrf
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"type_id": ["Remove the workshop schedule before changing its type."]}
        issue.refresh_from_db()
        assert issue.type.system_key == "workshop"

    def test_a_workshop_whose_trainer_left_can_still_be_renamed(self, enabled, workspace, create_user):
        """The assignee rule is settled when the assignees change, not on every edit."""
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user, status=TrainerProfile.Status.SUSPENDED)
        issue = _workshop(project, create_user, assignees=[create_user])
        client, csrf = _client(create_user)

        response = client.patch(_issue_url(project, issue), {"name": "Renamed"}, format="json", HTTP_X_CSRFTOKEN=csrf)

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        issue.refresh_from_db()
        assert issue.name == "Renamed"


@pytest.mark.contract
@pytest.mark.django_db
def test_the_public_api_also_lets_a_workshop_whose_trainer_left_be_renamed(enabled, workspace, create_user):
    project = _project(workspace, create_user)
    TrainerProfile.objects.create(workspace=workspace, user=create_user, status=TrainerProfile.Status.SUSPENDED)
    issue = _workshop(project, create_user, assignees=[create_user])
    token = APIToken.objects.create(user=create_user, label="Rules", token="workshop-rules-history-token")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)

    response = client.patch(
        f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/{issue.id}/",
        {"name": "Renamed"},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.data


# --- Schedule history --------------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestScheduleHistory:
    def test_scheduling_rescheduling_and_unscheduling_are_recorded(self, enabled, workspace, create_user, run_activity):
        project = _project(workspace, create_user, zone="Europe/Warsaw")
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user, assignees=[create_user])
        client, csrf = _client(create_user)
        url = _schedule_url(project, issue)

        first = run_activity(
            client.put, url, {"sessions": [_session(FIRST, create_user)]}, format="json", HTTP_X_CSRFTOKEN=csrf
        )
        session_id = first.data["sessions"][0]["id"]
        moved = run_activity(
            client.put,
            url,
            {"sessions": [_session(FIRST + timedelta(days=7), create_user, id=session_id)]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        removed = run_activity(client.delete, url, HTTP_X_CSRFTOKEN=csrf)

        assert (first.status_code, moved.status_code, removed.status_code) == (200, 200, 204)
        rows = list(
            IssueActivity.objects.filter(issue=issue, field="workshop_schedule")
            .order_by("created_at")
            .values_list("verb", "old_value", "new_value", "actor_id")
        )
        # Read in the project's zone: 08:00 UTC is 09:00 in Warsaw in January.
        assert rows == [
            ("created", "", "2027-01-12 09:00–13:00 (Europe/Warsaw)", create_user.id),
            (
                "updated",
                "2027-01-12 09:00–13:00 (Europe/Warsaw)",
                "2027-01-19 09:00–13:00 (Europe/Warsaw)",
                create_user.id,
            ),
            ("deleted", "2027-01-19 09:00–13:00 (Europe/Warsaw)", "", create_user.id),
        ]

    def test_saving_the_same_sessions_again_records_nothing(self, enabled, workspace, create_user, run_activity):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user, assignees=[create_user])
        client, csrf = _client(create_user)
        url = _schedule_url(project, issue)
        first = run_activity(
            client.put, url, {"sessions": [_session(FIRST, create_user)]}, format="json", HTTP_X_CSRFTOKEN=csrf
        )

        run_activity(
            client.put,
            url,
            {"sessions": [_session(FIRST, create_user, id=first.data["sessions"][0]["id"])]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert IssueActivity.objects.filter(issue=issue, field="workshop_schedule").count() == 1

    def test_checklist_dates_that_move_are_recorded_on_the_subtasks(
        self, enabled, workspace, create_user, run_activity
    ):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user, assignees=[create_user])
        _default_template(workspace)
        client, csrf = _client(create_user)
        client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/work-items/{issue.id}/apply-checklist/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        run_activity(
            client.put,
            _schedule_url(project, issue),
            {"sessions": [_session(FIRST, create_user)]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        materials = Issue.objects.get(parent=issue, name="Prepare materials")
        row = IssueActivity.objects.get(issue=materials, field="target_date")
        assert (row.old_value, row.new_value, row.actor_id) == ("", "2027-01-05", create_user.id)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_schedule_change_reaches_subscribers_as_a_notification(enabled, workspace, create_user):
    """The notification pipeline takes the new field like any other."""
    from plane.bgtasks.notification_task import notifications
    from plane.db.models import IssueSubscriber, Notification, UserNotificationPreference

    project = _project(workspace, create_user)
    subscriber = UserFactory()
    ProjectMember.objects.create(project=project, member=subscriber, workspace=workspace, role=15)
    UserNotificationPreference.objects.get_or_create(user=subscriber)
    issue = _workshop(project, create_user)
    IssueSubscriber.objects.create(issue=issue, subscriber=subscriber, project=project, workspace=workspace)
    activity = IssueActivity.objects.create(
        issue=issue,
        project=project,
        workspace=workspace,
        actor=create_user,
        verb="updated",
        field="workshop_schedule",
        old_value="2027-01-12 09:00–13:00 (UTC)",
        new_value="2027-01-19 09:00–13:00 (UTC)",
        comment="rescheduled the workshop",
    )
    from plane.app.serializers import IssueActivitySerializer

    notifications(
        type="workshop_schedule.activity.updated",
        issue_id=str(issue.id),
        actor_id=str(create_user.id),
        project_id=str(project.id),
        subscriber=True,
        issue_activities_created=json.dumps(IssueActivitySerializer([activity], many=True).data, default=str),
        requested_data=json.dumps({"sessions": activity.new_value}),
        current_instance=json.dumps({"sessions": activity.old_value}),
    )

    notification = Notification.objects.get(receiver=subscriber, entity_identifier=issue.id)
    assert notification.data["issue_activity"]["field"] == "workshop_schedule"
    assert notification.data["issue_activity"]["new_value"] == "2027-01-19 09:00–13:00 (UTC)"


# --- Checklist dates ---------------------------------------------------------


def _scheduled_workshop_with_checklist(workspace, create_user, *, zone="UTC", sessions=None):
    project = _project(workspace, create_user, zone=zone)
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    issue = _workshop(project, create_user, assignees=[create_user])
    _default_template(workspace)
    client, csrf = _client(create_user)
    client.post(
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/work-items/{issue.id}/apply-checklist/",
        {},
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    response = client.put(
        _schedule_url(project, issue),
        {"sessions": sessions or [_session(FIRST, create_user)]},
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert response.status_code == status.HTTP_200_OK, response.data
    return project, issue, client, csrf, response.data


@pytest.mark.contract
@pytest.mark.django_db
class TestChecklistDates:
    def test_rescheduling_moves_the_dates_the_checklist_set(self, enabled, workspace, create_user):
        project, issue, client, csrf, schedule = _scheduled_workshop_with_checklist(workspace, create_user)
        later = FIRST + timedelta(days=14)

        client.put(
            _schedule_url(project, issue),
            {"sessions": [_session(later, create_user, id=schedule["sessions"][0]["id"])]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert (
            Issue.objects.get(parent=issue, name="Prepare materials").target_date == (later - timedelta(days=7)).date()
        )
        assert (
            Issue.objects.get(parent=issue, name="Collect feedback").target_date == (later + timedelta(days=1)).date()
        )

    def test_a_date_set_by_hand_stays_when_the_workshop_moves(self, enabled, workspace, create_user):
        project, issue, client, csrf, schedule = _scheduled_workshop_with_checklist(workspace, create_user)
        feedback = Issue.objects.get(parent=issue, name="Collect feedback")
        chosen = (FIRST + timedelta(days=3)).date()

        edited = client.patch(
            _issue_url(project, feedback), {"target_date": chosen.isoformat()}, format="json", HTTP_X_CSRFTOKEN=csrf
        )
        client.put(
            _schedule_url(project, issue),
            {"sessions": [_session(FIRST + timedelta(days=14), create_user, id=schedule["sessions"][0]["id"])]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert edited.status_code == status.HTTP_204_NO_CONTENT, edited.data
        assert WorkshopChecklistOrigin.objects.get(issue=feedback).due_date_source == "manual"
        assert Issue.objects.get(pk=feedback.pk).target_date == chosen

    def test_a_date_dragged_on_the_timeline_stays_when_the_workshop_moves(self, enabled, workspace, create_user):
        project, issue, client, csrf, schedule = _scheduled_workshop_with_checklist(workspace, create_user)
        feedback = Issue.objects.get(parent=issue, name="Collect feedback")
        chosen = (FIRST + timedelta(days=3)).date()

        client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issue-dates/",
            {"updates": [{"id": str(feedback.id), "target_date": chosen.isoformat()}]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        client.put(
            _schedule_url(project, issue),
            {"sessions": [_session(FIRST + timedelta(days=14), create_user, id=schedule["sessions"][0]["id"])]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert Issue.objects.get(pk=feedback.pk).target_date == chosen

    def test_dates_count_from_the_earliest_session_not_the_first_listed(self, enabled, workspace, create_user):
        earlier = FIRST - timedelta(days=10)
        _, issue, *_ = _scheduled_workshop_with_checklist(
            workspace, create_user, sessions=[_session(FIRST, create_user), _session(earlier, create_user)]
        )

        assert (
            Issue.objects.get(parent=issue, name="Prepare materials").target_date
            == (earlier - timedelta(days=7)).date()
        )

    def test_dates_are_days_in_the_project_s_time_zone(self, enabled, workspace, create_user):
        # 20:00 UTC on the 12th is already the 13th in Auckland.
        late = datetime(2027, 1, 12, 20, 0, tzinfo=dt_timezone.utc)
        _, issue, *_ = _scheduled_workshop_with_checklist(
            workspace, create_user, zone="Pacific/Auckland", sessions=[_session(late, create_user, hours=2)]
        )

        assert Issue.objects.get(parent=issue, name="Collect feedback").target_date.isoformat() == "2027-01-14"


# --- The default checklist on every route ------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestDefaultChecklistOnEveryRoute:
    def test_a_workshop_created_in_the_app_gets_the_default_checklist(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        _default_template(workspace)
        client, csrf = _client(create_user)

        response = client.post(
            _issue_url(project),
            {
                "name": "Workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                "assignee_ids": [str(create_user.id)],
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        children = Issue.objects.filter(parent_id=response.data["id"])
        assert sorted(children.values_list("name", flat=True)) == ["Collect feedback", "Prepare materials"]
        assert set(
            WorkshopChecklistOrigin.objects.filter(issue__in=children).values_list("due_date_source", flat=True)
        ) == {"system"}

    def test_a_workshop_created_through_the_public_api_gets_the_default_checklist(
        self, enabled, workspace, create_user
    ):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        _default_template(workspace)
        token = APIToken.objects.create(user=create_user, label="Rules", token="workshop-default-checklist-token")
        client = APIClient()
        client.credentials(HTTP_X_API_KEY=token.token)

        response = client.post(
            f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/",
            {
                "name": "Workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                "assignees": [str(create_user.id)],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert Issue.objects.filter(parent_id=response.data["id"]).count() == 2

    def test_a_work_item_that_becomes_a_workshop_gets_the_default_checklist(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        _default_template(workspace)
        task_type, _ = ensure_project_system_types(project)
        task = Issue.objects.create(
            name="Will be a workshop", project=project, workspace=workspace, type=task_type, created_by=create_user
        )
        client, csrf = _client(create_user)

        response = client.patch(
            _issue_url(project, task),
            {"type_id": str(ensure_project_workshop_type(project).id), "assignee_ids": [str(create_user.id)]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        assert Issue.objects.filter(parent=task).count() == 2

    def test_becoming_a_workshop_keeps_the_no_key_lock_the_update_already_holds(self, enabled, workspace, create_user):
        """The type change has updated the row; applying the checklist must not upgrade that lock.

        A FOR UPDATE there upgrades the transaction's own no-key lock and
        deadlocks with an activity update already waiting on the row.
        """
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        _default_template(workspace)
        task_type, _ = ensure_project_system_types(project)
        task = Issue.objects.create(
            name="Will be a workshop", project=project, workspace=workspace, type=task_type, created_by=create_user
        )
        client, csrf = _client(create_user)

        with CaptureQueriesContext(connection) as queries:
            response = client.patch(
                _issue_url(project, task),
                {"type_id": str(ensure_project_workshop_type(project).id), "assignee_ids": [str(create_user.id)]},
                format="json",
                HTTP_X_CSRFTOKEN=csrf,
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        assert Issue.objects.filter(parent=task).count() == 2
        locks = _issue_row_locks(queries.captured_queries)
        assert locks
        assert all("FOR NO KEY UPDATE" in sql and "FOR UPDATE" not in sql for sql in locks), locks

    def test_an_imported_training_gets_the_default_checklist_already_dated(self, enabled, workspace, create_user):
        from plane.tests.contract.app.test_training_import_app import _occurrence, _rule

        settings = enabled
        from cryptography.fernet import Fernet

        settings.CALENDAR_TOKEN_ENCRYPTION_KEYS = (Fernet.generate_key().decode(),)
        from plane.ext.services.training_import import import_training

        project = _project(workspace, create_user)
        _default_template(workspace)
        occurrence = _occurrence(workspace, create_user, _rule(workspace))

        issue, error, _, _ = import_training(
            occurrence.event_key, workspace_id=workspace.id, project=project, actor=create_user
        )

        assert error is None
        materials = Issue.objects.get(parent=issue, name="Prepare materials")
        assert materials.target_date == (occurrence.starts_at - timedelta(days=7)).date()

    def test_applying_again_never_duplicates_a_subtask_even_after_a_rename(self, enabled, workspace, create_user):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        _default_template(workspace)
        client, csrf = _client(create_user)
        created = client.post(
            _issue_url(project),
            {
                "name": "Workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                "assignee_ids": [str(create_user.id)],
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        Issue.objects.filter(parent_id=created.data["id"], name="Prepare materials").update(name="Slides")

        again = client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/work-items/{created.data['id']}/apply-checklist/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

        assert again.status_code == status.HTTP_201_CREATED
        assert again.data["created"] == []
        assert Issue.objects.filter(parent_id=created.data["id"]).count() == 2


# --- Intake ------------------------------------------------------------------


def _intake_project(workspace, owner):
    from plane.db.models import Intake, WorkspaceMember

    project = _project(workspace, owner)
    project.intake_view = True
    project.save()
    Intake.objects.create(name="Intake", project=project, workspace=workspace, is_default=True)
    guest = UserFactory()
    WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
    ProjectMember.objects.create(project=project, member=guest, workspace=workspace, role=5)
    return project, guest


def _submit_workshop_to_intake(project, guest, **extra):
    client, csrf = _client(guest)
    response = client.post(
        f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/",
        {
            "issue": {
                "name": "Please run a workshop",
                "type_id": str(ensure_project_workshop_type(project).id),
                **extra,
            }
        },
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert response.status_code == status.HTTP_200_OK, response.data
    return Issue.objects.get(project=project, name="Please run a workshop")


def _intake_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{issue.id}/"


@pytest.mark.contract
@pytest.mark.django_db
class TestWorkshopsThroughIntake:
    def test_a_guest_submission_needs_no_trainer_and_gets_no_checklist(self, enabled, workspace, create_user):
        project, guest = _intake_project(workspace, create_user)
        _default_template(workspace)

        issue = _submit_workshop_to_intake(project, guest)

        assert issue.type.system_key == "workshop"
        assert not Issue.objects.filter(parent=issue).exists()

    def test_accepting_needs_a_trainer_then_applies_the_checklist_once(self, enabled, workspace, create_user):
        project, guest = _intake_project(workspace, create_user)
        _default_template(workspace)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _submit_workshop_to_intake(project, guest)
        client, csrf = _client(create_user)

        refused = client.patch(_intake_url(project, issue), {"status": 1}, format="json", HTTP_X_CSRFTOKEN=csrf)
        IssueAssignee.objects.create(issue=issue, assignee=create_user, project=project, workspace=workspace)
        accepted = client.patch(_intake_url(project, issue), {"status": 1}, format="json", HTTP_X_CSRFTOKEN=csrf)
        again = client.patch(_intake_url(project, issue), {"status": 1}, format="json", HTTP_X_CSRFTOKEN=csrf)

        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        assert refused.data == {"assignees": ["A Workshop requires at least one trainer."]}
        assert accepted.status_code == status.HTTP_200_OK, accepted.data
        assert again.status_code == status.HTTP_200_OK, again.data
        children = Issue.objects.filter(parent=issue)
        assert sorted(children.values_list("name", flat=True)) == ["Collect feedback", "Prepare materials"]
        assert set(children.values_list("created_by_id", flat=True)) == {create_user.id}

    def test_accepting_keeps_the_no_key_lock_the_update_already_holds(self, enabled, workspace, create_user):
        project, guest = _intake_project(workspace, create_user)
        _default_template(workspace)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _submit_workshop_to_intake(project, guest, assignee_ids=[str(create_user.id)])
        client, csrf = _client(create_user)

        with CaptureQueriesContext(connection) as queries:
            accepted = client.patch(_intake_url(project, issue), {"status": 1}, format="json", HTTP_X_CSRFTOKEN=csrf)

        assert accepted.status_code == status.HTTP_200_OK, accepted.data
        assert Issue.objects.filter(parent=issue).count() == 2
        locks = _issue_row_locks(queries.captured_queries)
        assert locks
        assert all("FOR NO KEY UPDATE" in sql and "FOR UPDATE" not in sql for sql in locks), locks

    def test_a_guest_naming_a_trainer_still_gets_no_checklist_until_accepted(self, enabled, workspace, create_user):
        project, guest = _intake_project(workspace, create_user)
        _default_template(workspace)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)

        issue = _submit_workshop_to_intake(project, guest, assignee_ids=[str(create_user.id)])

        assert list(issue.issue_assignee.values_list("assignee_id", flat=True)) == [create_user.id]
        assert not Issue.objects.filter(parent=issue).exists()
        client, csrf = _client(create_user)
        for _ in range(2):
            accepted = client.patch(_intake_url(project, issue), {"status": 1}, format="json", HTTP_X_CSRFTOKEN=csrf)
            assert accepted.status_code == status.HTTP_200_OK, accepted.data
        children = Issue.objects.filter(parent=issue)
        assert sorted(children.values_list("name", flat=True)) == ["Collect feedback", "Prepare materials"]
        assert set(children.values_list("created_by_id", flat=True)) == {create_user.id}
