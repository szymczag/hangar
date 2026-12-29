# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""When a Workshop's checklist tasks are due, and which of them a new schedule moves."""

import threading
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from freezegun import freeze_time
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueActivity,
    IssueAssignee,
    Notification,
    Project,
    ProjectMember,
    State,
    User,
    UserNotificationPreference,
    WorkspaceMember,
)
from plane.ext.models import (
    TrainerProfile,
    WorkshopChecklistItem,
    WorkshopChecklistOrigin,
    WorkshopChecklistTemplate,
    WorkshopSchedule,
    WorkshopSession,
)
from plane.ext.services.checklist_notices import DUE_DATES_CHANGED, send_checklist_notices
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.ext.services.workshop_checklist import apply_checklist_template
from plane.ext.services.workshop_schedule import replace_workshop_schedule

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

# 09:00 in Warsaw.
FIRST = datetime(2027, 5, 10, 7, 0, tzinfo=dt_timezone.utc)
ITEMS = (("Room", -21), ("Materials", -7), ("Deliver", 0), ("Survey", 1))


@pytest.fixture(autouse=True)
def enabled(settings):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True


@pytest.fixture(autouse=True)
def clock():
    # Loaded before the clock stops: some client libraries subclass datetime when imported.
    import plane.urls  # noqa: F401

    with freeze_time("2027-04-01T10:00:00Z") as frozen:
        yield frozen


@pytest.fixture
def workshop(workspace, create_user):
    project = Project.objects.create(
        name="Training", identifier="TRN", workspace=workspace, created_by=create_user, timezone="Europe/Warsaw"
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    for name, group in (("Backlog", "backlog"), ("Done", "completed"), ("Cancelled", "cancelled")):
        State.objects.create(name=name, project=project, workspace=workspace, group=group, default=group == "backlog")
    ensure_project_system_types(project)
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    issue = Issue.objects.create(
        name="NetSec workshop",
        project=project,
        workspace=workspace,
        type=ensure_project_workshop_type(project),
        created_by=create_user,
    )
    IssueAssignee.objects.create(issue=issue, assignee=create_user, project=project, workspace=workspace)
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Standard", is_default=True)
    for position, (title, offset) in enumerate(ITEMS):
        WorkshopChecklistItem.objects.create(template=template, position=position, title=title, offset_days=offset)
    return issue


@pytest.fixture
def tasks(workshop, create_user):
    template = WorkshopChecklistTemplate.objects.get(workspace=workshop.workspace)
    apply_checklist_template(template=template, issue=workshop, actor=create_user)
    return workshop


def _session(starts_at, *, hours=8, **extra):
    return {
        "starts_at": starts_at.isoformat(),
        "ends_at": (starts_at + timedelta(hours=hours)).isoformat(),
        **extra,
    }


def _days(starts_at, count):
    return [_session(starts_at + timedelta(days=day)) for day in range(count)]


def _url(issue):
    return (
        f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/workshop-schedule/"
    )


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _save(user, issue, sessions):
    response = _client(user).put(_url(issue), {"sessions": sessions}, format="json")
    assert response.status_code == 200, response.data
    return response.data


def _dates(issue):
    return {
        name: str(value)[5:] if value else None
        for name, value in Issue.objects.filter(parent=issue).values_list("name", "target_date")
    }


def _finish(issue, name, group="completed"):
    Issue.objects.filter(parent=issue, name=name).update(
        state=State.objects.get(project_id=issue.project_id, group=group)
    )


class TestTheRule:
    def test_after_tasks_count_from_the_last_day(self, tasks, create_user):
        data = _save(create_user, tasks, _days(FIRST, 3))

        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": "05-10", "Survey": "05-13"}
        assert data["checklist_dates"] == {"changed": 4, "due_today": 0}

    def test_an_end_at_midnight_belongs_to_the_day_before(self, tasks, create_user):
        # 14:00 to 24:00 in Warsaw.
        _save(create_user, tasks, [_session(FIRST + timedelta(hours=5), hours=10)])

        assert _dates(tasks)["Survey"] == "05-11"

    def test_short_notice_makes_passed_days_today_and_keeps_the_offset(self, tasks, create_user, clock):
        clock.move_to("2027-05-06T10:00:00Z")

        data = _save(create_user, tasks, [_session(FIRST)])

        assert _dates(tasks) == {"Room": "05-06", "Materials": "05-06", "Deliver": "05-10", "Survey": "05-11"}
        assert data["checklist_dates"] == {"changed": 4, "due_today": 2}

        data = _save(create_user, tasks, [_session(FIRST + timedelta(days=30))])

        assert _dates(tasks) == {"Room": "05-19", "Materials": "06-02", "Deliver": "06-09", "Survey": "06-10"}
        assert data["checklist_dates"] == {"changed": 4, "due_today": 0}

    def test_today_is_the_project_s_day(self, tasks, create_user, clock):
        # Already the 7th in Warsaw.
        clock.move_to("2027-05-06T22:30:00Z")

        _save(create_user, tasks, [_session(FIRST)])

        assert _dates(tasks)["Room"] == "05-07"

    def test_a_checklist_added_to_a_scheduled_workshop_follows_the_same_rule(self, workshop, create_user, clock):
        _save(create_user, workshop, _days(FIRST, 2))
        clock.move_to("2027-05-06T10:00:00Z")

        response = _client(create_user).post(
            _url(workshop).replace("workshop-schedule", "apply-checklist"), {}, format="json"
        )

        assert response.status_code == 201, response.data
        assert response.data["due_today"] == 2
        assert _dates(workshop) == {"Room": "05-06", "Materials": "05-06", "Deliver": "05-10", "Survey": "05-12"}

    def test_a_workshop_in_the_past_keeps_the_real_days(self, tasks, create_user, clock):
        clock.move_to("2027-06-01T10:00:00Z")

        data = _save(create_user, tasks, [_session(FIRST)])

        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": "05-10", "Survey": "05-11"}
        assert data["checklist_dates"] == {"changed": 4, "due_today": 0}


class TestWhatMoves:
    def test_finished_tasks_and_dates_set_by_hand_stay(self, tasks, create_user):
        _save(create_user, tasks, [_session(FIRST)])
        _finish(tasks, "Room")
        _finish(tasks, "Materials", "cancelled")
        deliver = Issue.objects.get(parent=tasks, name="Deliver")
        response = _client(create_user).patch(
            f"/api/workspaces/{tasks.workspace.slug}/projects/{tasks.project_id}/issues/{deliver.id}/",
            {"target_date": "2027-05-09"},
            format="json",
        )
        assert response.status_code == 204, response.data

        data = _save(create_user, tasks, [_session(FIRST + timedelta(days=7))])

        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": "05-09", "Survey": "05-18"}
        assert data["checklist_dates"] == {"changed": 1, "due_today": 0}

    def test_a_reopened_task_follows_the_next_move(self, tasks, create_user):
        _save(create_user, tasks, [_session(FIRST)])
        _finish(tasks, "Room")
        _save(create_user, tasks, [_session(FIRST + timedelta(days=7))])
        _finish(tasks, "Room", "backlog")
        assert _dates(tasks)["Room"] == "04-19"

        _save(create_user, tasks, [_session(FIRST + timedelta(days=8))])

        assert _dates(tasks)["Room"] == "04-27"

    def test_saving_without_moving_leaves_an_overdue_task_alone(self, tasks, create_user, clock):
        saved = _save(create_user, tasks, [_session(FIRST)])
        clock.move_to("2027-05-06T10:00:00Z")

        # Another hour, the same day.
        data = _save(create_user, tasks, [_session(FIRST, hours=7, id=saved["sessions"][0]["id"])])

        assert _dates(tasks)["Room"] == "04-19"
        assert data["checklist_dates"] == {"changed": 0, "due_today": 0}

    def test_a_longer_workshop_moves_only_the_tasks_after_it(self, tasks, create_user, clock):
        saved = _save(create_user, tasks, [_session(FIRST)])
        clock.move_to("2027-05-06T10:00:00Z")

        data = _save(
            create_user,
            tasks,
            [_session(FIRST, id=saved["sessions"][0]["id"]), _session(FIRST + timedelta(days=1))],
        )

        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": "05-10", "Survey": "05-12"}
        assert data["checklist_dates"] == {"changed": 1, "due_today": 0}

    def test_a_multi_day_workshop_dated_by_an_earlier_release_changes_when_it_is_rescheduled(self, tasks, create_user):
        saved = _save(create_user, tasks, _days(FIRST, 3))
        Issue.objects.filter(parent=tasks, name="Survey").update(target_date="2027-05-11")
        same = [_session(FIRST + timedelta(days=day), id=saved["sessions"][day]["id"]) for day in range(3)]

        _save(create_user, tasks, same)
        assert _dates(tasks)["Survey"] == "05-11"

        # An earlier first day; the last one stays.
        _save(create_user, tasks, [_session(FIRST - timedelta(days=1)), *same])
        assert _dates(tasks)["Survey"] == "05-13"

    def test_removing_the_schedule_clears_the_dates_it_set(self, tasks, create_user):
        _save(create_user, tasks, [_session(FIRST)])
        _finish(tasks, "Room")
        materials = Issue.objects.get(parent=tasks, name="Materials")
        WorkshopChecklistOrigin.objects.filter(issue=materials).update(due_date_source="manual")

        assert _client(create_user).delete(_url(tasks)).status_code == 204

        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": None, "Survey": None}

        _save(create_user, tasks, [_session(FIRST)])
        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-03", "Deliver": "05-10", "Survey": "05-11"}

    def test_the_queries_for_one_more_task_stay_constant(self, tasks, create_user):
        def queries(starts_at):
            with CaptureQueriesContext(connection) as captured, transaction.atomic():
                replace_workshop_schedule(issue=tasks, data={"sessions": [_session(starts_at)]}, actor=create_user)
            return len(captured)

        _save(create_user, tasks, [_session(FIRST)])
        few = queries(FIRST + timedelta(days=1))
        template = WorkshopChecklistTemplate.objects.get(workspace=tasks.workspace)
        for position in range(10, 20):
            WorkshopChecklistItem.objects.create(
                template=template, position=position, title=f"Extra {position}", offset_days=-position
            )
        apply_checklist_template(template=template, issue=tasks, actor=create_user)

        assert queries(FIRST + timedelta(days=2)) == few


class TestNotices:
    @pytest.fixture
    def holder(self, tasks):
        user = User.objects.create(email="holder@hangar.test", username="holder", display_name="Holder")
        WorkspaceMember.objects.create(workspace=tasks.workspace, member=user, role=15)
        ProjectMember.objects.create(project=tasks.project, member=user, workspace=tasks.workspace, role=15)
        UserNotificationPreference.objects.get_or_create(user=user)
        for task in Issue.objects.filter(parent=tasks):
            IssueAssignee.objects.create(issue=task, assignee=user, project=tasks.project, workspace=tasks.workspace)
        return user

    def _send(self, issue, actor, *names):
        send_checklist_notices(
            field=DUE_DATES_CHANGED,
            workshop_id=issue.id,
            task_ids=list(Issue.objects.filter(parent=issue, name__in=names).values_list("id", flat=True)),
            actor_id=actor.id,
        )

    def _waiting(self, user):
        return EmailNotificationLog.objects.get(receiver=user, processed_at__isnull=True).data["issue_activity"][
            "new_value"
        ]

    def test_a_smaller_second_move_keeps_the_other_tasks_in_the_waiting_email(self, tasks, holder, create_user, clock):
        _save(create_user, tasks, [_session(FIRST)])
        self._send(tasks, create_user, "Materials", "Deliver", "Survey")
        _finish(tasks, "Deliver")
        Issue.objects.filter(parent=tasks, name="Survey").update(target_date="2027-05-13")
        clock.tick(60)
        self._send(tasks, create_user, "Survey")

        assert self._waiting(holder) == "Materials: 2027-05-03\nSurvey: 2027-05-13"
        newest = Notification.objects.filter(receiver=holder).order_by("-created_at").first()
        assert newest.data["issue_activity"]["new_value"] == "1"

    def test_a_cleared_date_is_named_as_such(self, tasks, holder, create_user):
        self._send(tasks, create_user, "Survey")

        assert self._waiting(holder) == "Survey: no due date"


def _planned(tasks, trainer, clock, monkeypatch):
    """A plan for the Workshop, and the call that books its session."""
    from plane.tests.contract.app.test_capacity_app import _readable_calendar

    _readable_calendar(monkeypatch)
    weekdays = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    TrainerProfile.objects.filter(user=trainer).update(
        weekly_schedule={day: [{"start": "00:00", "end": "23:59"}] for day in weekdays}
    )
    clock.move_to("2027-05-06T10:00:00Z")
    client = _client(trainer)
    plans = f"/api/workspaces/{tasks.workspace.slug}/capacity/plans/"
    draft = client.post(
        plans,
        {
            "title": "NetSec workshop",
            "duration_minutes": 240,
            "preparation_minutes": 0,
            "travel_before_minutes": 0,
            "travel_after_minutes": 0,
            "trainer_ids": [str(trainer.id)],
            "issue_id": str(tasks.id),
        },
        format="json",
    ).data
    return lambda: client.post(
        f"{plans}{draft['id']}/schedule/",
        {
            "revision": draft["revision"],
            "trainer_id": str(trainer.id),
            "workshop_starts_at": FIRST.isoformat(),
            "idempotency_key": "6f0c0f0e-5f0e-4d8e-9a55-0d6f4f4d2a11",
        },
        format="json",
    )


@pytest.mark.django_db(transaction=True)
class TestConcurrentChanges:
    def _in_thread(self, call):
        errors = []

        def run():
            try:
                call()
            except Exception as error:
                errors.append(error)
            finally:
                connection.close()

        thread = threading.Thread(target=run)
        thread.start()
        return thread, errors

    def _wait_for_lock(self):
        for _ in range(200):
            with connection.cursor() as cursor:
                # Another worker of a parallel run waits in its own database. A wait for a row names
                # no database, so the process is found by the other locks it holds in this one.
                cursor.execute(
                    "SELECT count(*) FROM pg_locks WHERE NOT granted AND pid IN (SELECT pid FROM pg_locks"
                    " WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
                )
                if cursor.fetchone()[0]:
                    return
            threading.Event().wait(0.05)
        raise AssertionError("the move did not wait")

    def test_a_task_finished_while_the_workshop_moves_keeps_its_date(self, tasks, create_user):
        _save(create_user, tasks, [_session(FIRST)])

        with transaction.atomic():
            _finish(tasks, "Room")
            thread, errors = self._in_thread(lambda: _save(create_user, tasks, [_session(FIRST + timedelta(days=7))]))
            self._wait_for_lock()
        thread.join(20)

        assert not errors
        assert _dates(tasks) == {"Room": "04-19", "Materials": "05-10", "Deliver": "05-17", "Survey": "05-18"}

    def test_two_notices_at_once_leave_one_email(self, tasks, create_user):
        holder = User.objects.create(email="holder@hangar.test", username="holder", display_name="Holder")
        ProjectMember.objects.create(project=tasks.project, member=holder, workspace=tasks.workspace, role=15)
        UserNotificationPreference.objects.get_or_create(user=holder)
        ids = list(Issue.objects.filter(parent=tasks).values_list("id", flat=True))
        for task_id in ids:
            IssueAssignee.objects.create(
                issue_id=task_id, assignee=holder, project=tasks.project, workspace=tasks.workspace
            )

        # Two people: one person's two notices already wait for each other to subscribe that person.
        other = User.objects.create(email="coordinator@hangar.test", username="coordinator")

        def notify(actor):
            send_checklist_notices(field=DUE_DATES_CHANGED, workshop_id=tasks.id, task_ids=ids, actor_id=actor.id)

        with transaction.atomic():
            notify(create_user)
            thread, errors = self._in_thread(lambda: notify(other))
            self._wait_for_lock()
        thread.join(20)

        assert not errors
        assert EmailNotificationLog.objects.filter(receiver=holder, processed_at__isnull=True).count() == 1

    def test_the_planner_waits_for_a_notice_to_its_trainer(self, tasks, create_user, clock, monkeypatch):
        coordinator = User.objects.create(email="coordinator@hangar.test", username="coordinator")
        task = Issue.objects.get(parent=tasks, name="Room")
        IssueAssignee.objects.create(issue=task, assignee=create_user, project=tasks.project, workspace=tasks.workspace)
        book = _planned(tasks, create_user, clock, monkeypatch)
        responses = []

        with transaction.atomic():
            Issue.objects.select_for_update(no_key=True).get(pk=tasks.pk)
            thread, errors = self._in_thread(lambda: responses.append(book()))
            self._wait_for_lock()
            send_checklist_notices(
                field=DUE_DATES_CHANGED, workshop_id=tasks.id, task_ids=[task.id], actor_id=coordinator.id
            )
        thread.join(20)

        assert not errors
        assert [response.status_code for response in responses] == [201]
        assert Notification.objects.filter(receiver=create_user, title=DUE_DATES_CHANGED).exists()

    def test_the_dates_agree_with_the_move_that_came_last(self, tasks, create_user):
        _save(create_user, tasks, [_session(FIRST)])

        with transaction.atomic():
            replace_workshop_schedule(
                issue=tasks, data={"sessions": [_session(FIRST + timedelta(days=7))]}, actor=create_user
            )
            thread, errors = self._in_thread(lambda: _client(create_user).delete(_url(tasks)))
            self._wait_for_lock()
        thread.join(20)

        assert not errors
        assert not WorkshopSchedule.objects.filter(issue=tasks).exists()
        assert not WorkshopSession.objects.exists()
        assert set(_dates(tasks).values()) == {None}


def test_the_history_records_a_cleared_date(tasks, create_user, django_capture_on_commit_callbacks):
    _save(create_user, tasks, [_session(FIRST)])
    with (
        mock.patch.object(issue_activity, "delay", side_effect=issue_activity),
        django_capture_on_commit_callbacks(execute=True),
    ):
        _client(create_user).delete(_url(tasks))

    survey = IssueActivity.objects.get(issue__name="Survey", field="target_date")
    assert (survey.old_value, survey.new_value) == ("2027-05-11", "")


def test_the_planner_dates_the_tasks_and_says_how_many(tasks, create_user, clock, monkeypatch):
    response = _planned(tasks, create_user, clock, monkeypatch)()

    assert response.status_code == 201, response.data
    assert response.data["checklist_dates"] == {"changed": 4, "due_today": 2}
    assert _dates(tasks) == {"Room": "05-06", "Materials": "05-06", "Deliver": "05-10", "Survey": "05-11"}
