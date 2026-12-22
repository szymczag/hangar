# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a client can rely on when a Workshop's schedule changes or is refused.

- Every refusal carries a stable machine `code` and the values its message
  names, next to the unchanged English `error`, on the app and public routes.
- A session booked through the planner reaches the work item's history the way
  an edit in the schedule editor does.
"""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import APIToken, Issue, IssueActivity, IssueAssignee, Project, ProjectMember, State
from plane.ext.models import TrainerProfile, WorkshopSchedule, WorkshopSession
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type

FIRST = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)
ALL_WEEK = {day: [{"start": "00:00", "end": "23:59"}] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def enabled(settings):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
    return settings


@pytest.fixture
def run_activity(django_capture_on_commit_callbacks):
    """Run the activity task in-process, so its rows can be read back."""

    def run(callable_, *args, **kwargs):
        with (
            mock.patch.object(issue_activity, "delay", side_effect=lambda **task: issue_activity(**task)),
            mock.patch("plane.bgtasks.issue_activities_task.notifications"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            return callable_(*args, **kwargs)

    return run


def _project(workspace, owner):
    project = Project.objects.create(name="Training", identifier="TRN", workspace=workspace, created_by=owner)
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    ensure_project_workshop_type(project)
    return project


def _workshop(project, trainer=None):
    issue = Issue.objects.create(
        name="NetSec workshop", project=project, workspace=project.workspace, type=ensure_project_workshop_type(project)
    )
    if trainer is not None:
        IssueAssignee.objects.create(issue=issue, assignee=trainer, project=project, workspace=project.workspace)
    return issue


def _session(starts_at=FIRST, hours=4, **extra):
    return {"starts_at": starts_at.isoformat(), "ends_at": (starts_at + timedelta(hours=hours)).isoformat(), **extra}


def _app(user, project, issue):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    csrf = client.get("/auth/get-csrf-token/").data["csrf_token"]
    url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/{issue.id}/workshop-schedule/"
    return lambda body: client.put(url, body, format="json", HTTP_X_CSRFTOKEN=csrf)


def _public(user, project, issue):
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=user).token)
    url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/{issue.id}/workshop-schedule/"
    return lambda body: client.put(url, body, format="json")


ROUTES = pytest.mark.parametrize("route", [_app, _public], ids=["app", "v1"])


# --- The codes are part of the API --------------------------------------------


# (body, status, code, params, error). The English text is pinned with its code:
# clients written before the codes existed still read it.
REFUSALS = [
    ({"sessions": []}, 400, "session_count", {"max": 50}, "A Workshop requires between 1 and 50 sessions."),
    ({"sessions": ["9:00"]}, 400, "invalid_session", {"session": 1}, "Session 1 must be an object."),
    (
        {"sessions": [_session(), {"starts_at": "2027-01-12T08:00:00", "ends_at": "2027-01-12T12:00:00"}]},
        400,
        "invalid_range",
        {"session": 2},
        "Session 2 requires a valid timezone-aware range.",
    ),
    ({"sessions": [_session(hours=24 * 8)]}, 400, "too_long", {"session": 1}, "Session 1 may not exceed seven days."),
    (
        {"sessions": [_session(travel_before_minutes="soon")]},
        400,
        "invalid_buffer",
        {"session": 1, "field": "travel_before_minutes"},
        "Session 1: travel_before_minutes must be an integer.",
    ),
    (
        {"sessions": [_session(preparation_minutes=2000)]},
        400,
        "invalid_buffer",
        {"session": 1, "field": "preparation_minutes"},
        "Session 1: preparation_minutes must be between 0 and 1440.",
    ),
    (
        {"sessions": [_session(trainer_ids=[])]},
        400,
        "session_no_trainer",
        {"session": 1},
        "Session 1 requires at least one trainer.",
    ),
    (
        {"sessions": [_session(trainer_ids=["not-a-uuid"])]},
        400,
        "invalid_trainer_id",
        {"session": 1},
        "Session 1 contains an invalid trainer ID.",
    ),
    (
        {"sessions": [_session(trainer_ids=[str(uuid4())])]},
        400,
        "trainer_not_assignee",
        {"session": 1},
        "Every trainer in session 1 must be an active Workshop assignee.",
    ),
    ({"sessions": [_session(id="soon")]}, 400, "invalid_session_id", {"session": 1}, "A session ID must be a UUID."),
    (
        {"sessions": [_session(id=str(uuid4()))]},
        400,
        "unknown_session",
        {},
        "Session IDs must be unique and belong to this Workshop.",
    ),
    (
        {"sessions": [_session(), _session(FIRST + timedelta(hours=2))]},
        409,
        "same_trainer_twice",
        {"first": 1, "second": 2},
        "Sessions 1 and 2 put the same trainer in two places at once.",
    ),
]


@pytest.mark.contract
@pytest.mark.django_db
class TestRefusalCodes:
    @ROUTES
    @pytest.mark.parametrize(("body", "status_code", "code", "params", "error"), REFUSALS)
    def test_a_refusal_names_its_code_beside_the_unchanged_message(
        self, enabled, workspace, create_user, route, body, status_code, code, params, error
    ):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user)

        response = route(create_user, project, issue)(body)

        assert response.status_code == status_code
        assert response.data == {"error": error, "code": code, "params": params}
        assert not WorkshopSchedule.objects.filter(issue=issue).exists()

    @ROUTES
    def test_a_session_on_somebody_else_s_booking_names_the_trainer(self, enabled, workspace, create_user, route):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        taken = _workshop(project, create_user)
        schedule = WorkshopSchedule.objects.create(issue=taken, starts_at=FIRST, ends_at=FIRST + timedelta(hours=4))
        WorkshopSession.objects.create(
            schedule=schedule, position=0, starts_at=FIRST, ends_at=FIRST + timedelta(hours=4)
        ).trainers.add(create_user)
        issue = _workshop(project, create_user)

        response = route(create_user, project, issue)({"sessions": [_session(FIRST + timedelta(hours=1))]})

        name = create_user.display_name
        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data == {
            "error": f"Session 1 collides with something already booked for {name}.",
            "code": "double_booked",
            "params": {"session": 1, "trainer": name},
        }

    @ROUTES
    def test_a_workshop_without_a_trainer(self, enabled, workspace, create_user, route):
        project = _project(workspace, create_user)
        issue = _workshop(project)

        response = route(create_user, project, issue)({"sessions": [_session()]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {
            "error": "A Workshop requires at least one trainer.",
            "code": "no_trainer",
            "params": {},
        }

    @ROUTES
    def test_a_workshop_whose_trainer_is_suspended(self, enabled, workspace, create_user, route):
        project = _project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user, status=TrainerProfile.Status.SUSPENDED)
        issue = _workshop(project, create_user)

        response = route(create_user, project, issue)({"sessions": [_session()]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {
            "error": "Every Workshop assignee must be an active trainer.",
            "code": "inactive_assignee",
            "params": {},
        }

    def test_a_work_item_that_is_not_a_workshop(self, enabled, workspace, create_user):
        # The public route answers 404 for this before the schedule is asked.
        project = _project(workspace, create_user)
        task = Issue.objects.create(name="Not a workshop", project=project, workspace=workspace)

        response = _app(create_user, project, task)({"sessions": [_session()]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {
            "error": "Only Workshop work items may be scheduled.",
            "code": "not_workshop",
            "params": {},
        }


# --- The planner writes history -----------------------------------------------


def _future_monday_at(hour):
    today = timezone.localdate()
    monday = today + timedelta(days=(7 - today.weekday()) or 7)
    return datetime(monday.year, monday.month, monday.day, hour, 0, tzinfo=dt_timezone.utc)


@pytest.mark.contract
@pytest.mark.django_db
def test_a_session_booked_in_the_planner_is_recorded_in_the_history(
    enabled, workspace, create_user, run_activity, monkeypatch
):
    from plane.ext.capacity import booking

    monkeypatch.setattr(booking, "_google_busy", lambda *args, **kwargs: ([], "connected", "fresh"))
    TrainerProfile.objects.create(workspace=workspace, user=create_user, weekly_schedule=ALL_WEEK)
    project = _project(workspace, create_user)
    issue = _workshop(project)
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(create_user)
    csrf = client.get("/auth/get-csrf-token/").data["csrf_token"]
    plan = client.post(
        f"/api/workspaces/{workspace.slug}/capacity/plans/",
        {"title": "Training", "duration_minutes": 60, "trainer_ids": [str(create_user.id)], "issue_id": str(issue.id)},
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert plan.status_code == status.HTTP_201_CREATED, plan.data
    plan = plan.data
    url = f"/api/workspaces/{workspace.slug}/capacity/plans/{plan['id']}/schedule/"

    def book(starts_at, revision, key):
        body = {
            "revision": revision,
            "trainer_id": str(create_user.id),
            "workshop_starts_at": starts_at.isoformat(),
            "idempotency_key": key,
        }
        return run_activity(client.post, url, body, format="json", HTTP_X_CSRFTOKEN=csrf)

    monday = _future_monday_at(10)
    first = book(monday, plan["revision"], str(uuid4()))
    assert first.status_code == status.HTTP_201_CREATED, first.data
    key = str(uuid4())
    second = book(monday + timedelta(days=1), first.data["revision"], key)
    replay = book(monday + timedelta(days=1), first.data["revision"], key)

    assert (first.status_code, second.status_code, replay.status_code) == (201, 201, 200)
    day_one = f"{monday:%Y-%m-%d} 10:00–11:00"
    day_two = f"{monday + timedelta(days=1):%Y-%m-%d} 10:00–11:00"
    rows = list(
        IssueActivity.objects.filter(issue=issue, field="workshop_schedule")
        .order_by("created_at")
        .values_list("verb", "old_value", "new_value", "actor_id")
    )
    assert rows == [
        ("created", "", f"{day_one} (UTC)", create_user.id),
        ("updated", f"{day_one} (UTC)", f"{day_one}, {day_two} (UTC)", create_user.id),
    ]
