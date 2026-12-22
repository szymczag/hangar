# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A Workshop's schedule through the public API.

- GET for project admins, members and guests; a restricted guest sees only the
  Workshops they created. PUT and DELETE for admins and members.
- 404 when capacity planning is off, the project does not offer Workshops, the
  work item is not a Workshop, or it lives in another project or workspace.
- Validation errors answer 400 and collisions 409, with the app's messages.
- History and audit as in the app; sending the same sessions again changes nothing.
"""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import (
    APIToken,
    Issue,
    IssueActivity,
    IssueAssignee,
    Project,
    ProjectMember,
    State,
    Workspace,
    WorkspaceMember,
)
from plane.db.models.issue_type import ProjectIssueType
from plane.ext.models import CapacityAuditEvent, TrainerProfile, WorkshopSchedule, WorkshopSession
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.tests.factories import UserFactory

ADMIN, MEMBER, GUEST = 20, 15, 5
FIRST = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)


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


def _token_client(user):
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=user).token)
    return client


def _project(workspace, owner, *, identifier="TRN", guest_view_all_features=False):
    project = Project.objects.create(
        name=f"Training {identifier}",
        identifier=identifier,
        workspace=workspace,
        created_by=owner,
        guest_view_all_features=guest_view_all_features,
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=ADMIN)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    ensure_project_workshop_type(project)
    return project


def _person(workspace, project, role):
    user = UserFactory()
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    return user


def _workshop(project, creator, trainer):
    issue = Issue(
        name="NetSec workshop",
        project=project,
        workspace=project.workspace,
        type=ensure_project_workshop_type(project),
    )
    # Passed to save(): without a request user, a `created_by` given to the
    # constructor is cleared.
    issue.save(created_by_id=creator.id)
    IssueAssignee.objects.create(issue=issue, assignee=trainer, project=project, workspace=project.workspace)
    return issue


def _session(starts_at=FIRST, hours=4, trainer=None, **extra):
    body = {"starts_at": starts_at.isoformat(), "ends_at": (starts_at + timedelta(hours=hours)).isoformat(), **extra}
    if trainer is not None:
        body["trainer_ids"] = [str(trainer.id)]
    return body


def _url(project, issue, prefix="work-items"):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/{prefix}/{issue.id}/workshop-schedule/"


def _scheduled(issue, trainer, starts_at=FIRST, hours=4):
    schedule = WorkshopSchedule.objects.create(
        issue=issue, starts_at=starts_at, ends_at=starts_at + timedelta(hours=hours)
    )
    session = WorkshopSession.objects.create(
        schedule=schedule, position=0, starts_at=starts_at, ends_at=starts_at + timedelta(hours=hours)
    )
    session.trainers.add(trainer)
    return schedule


@pytest.fixture
def setup(enabled, workspace, create_user):
    """A project offering Workshops, its admin as the active trainer, and a Workshop."""
    project = _project(workspace, create_user)
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    issue = _workshop(project, create_user, create_user)
    return project, issue


# --- Authentication and roles -------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestWhoMay:
    def test_a_request_without_a_token_is_refused(self, setup):
        project, issue = setup

        response = APIClient().get(_url(project, issue))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_a_session_login_is_not_enough(self, setup, create_user):
        project, issue = setup
        client = APIClient()
        client.force_login(create_user)

        response = client.get(_url(project, issue))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_an_admin_schedules_reads_and_removes(self, setup, create_user):
        project, issue = setup
        client = _token_client(create_user)

        written = client.put(_url(project, issue), {"sessions": [_session()]}, format="json")
        read = client.get(_url(project, issue))
        removed = client.delete(_url(project, issue))
        gone = client.get(_url(project, issue))

        assert written.status_code == status.HTTP_200_OK, written.data
        assert read.status_code == status.HTTP_200_OK
        assert read.data["issue_id"] == str(issue.id)
        assert [s["trainer_ids"] for s in read.data["sessions"]] == [[str(create_user.id)]]
        assert read.data["sessions"][0]["id"] == written.data["sessions"][0]["id"]
        assert removed.status_code == status.HTTP_204_NO_CONTENT
        assert gone.status_code == status.HTTP_404_NOT_FOUND
        assert not WorkshopSchedule.objects.filter(issue=issue).exists()

    def test_a_member_schedules_and_removes(self, setup, workspace):
        project, issue = setup
        member = _person(workspace, project, MEMBER)
        client = _token_client(member)

        written = client.put(_url(project, issue), {"sessions": [_session()]}, format="json")
        removed = client.delete(_url(project, issue))

        assert (written.status_code, removed.status_code) == (200, 204)

    def test_a_guest_reads_but_may_not_write(self, enabled, workspace, create_user):
        project = _project(workspace, create_user, guest_view_all_features=True)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        issue = _workshop(project, create_user, create_user)
        _scheduled(issue, create_user)
        client = _token_client(_person(workspace, project, GUEST))

        read = client.get(_url(project, issue))
        written = client.put(_url(project, issue), {"sessions": [_session(FIRST + timedelta(days=1))]}, format="json")
        removed = client.delete(_url(project, issue))

        assert read.status_code == status.HTTP_200_OK
        assert (written.status_code, removed.status_code) == (403, 403)
        assert WorkshopSession.objects.get(schedule__issue=issue).starts_at == FIRST

    def test_a_restricted_guest_sees_only_workshops_they_created(self, setup, workspace, create_user):
        project, issue = setup
        _scheduled(issue, create_user)
        guest = _person(workspace, project, GUEST)
        own = _workshop(project, guest, create_user)
        _scheduled(own, create_user, starts_at=FIRST + timedelta(days=3))
        client = _token_client(guest)

        hidden = client.get(_url(project, issue))
        visible = client.get(_url(project, own))

        assert hidden.status_code == status.HTTP_404_NOT_FOUND
        assert hidden.data == {"error": "The requested resource does not exist."}
        assert visible.status_code == status.HTTP_200_OK

    def test_someone_outside_the_project_is_refused(self, setup, workspace):
        project, issue = setup
        outsider = UserFactory()
        WorkspaceMember.objects.create(workspace=workspace, member=outsider, role=MEMBER)
        client = _token_client(outsider)

        read = client.get(_url(project, issue))
        written = client.put(_url(project, issue), {"sessions": [_session()]}, format="json")

        assert (read.status_code, written.status_code) == (403, 403)
        assert not WorkshopSchedule.objects.filter(issue=issue).exists()

    def test_the_deprecated_issues_prefix_reaches_the_same_endpoint(self, setup, create_user):
        project, issue = setup
        client = _token_client(create_user)

        response = client.put(_url(project, issue, prefix="issues"), {"sessions": [_session()]}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert WorkshopSession.objects.filter(schedule__issue=issue).count() == 1


# --- What answers 404 -----------------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestNotFound:
    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    def test_capacity_planning_off(self, setup, create_user, settings, method):
        project, issue = setup
        _scheduled(issue, create_user)
        settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = False

        response = getattr(_token_client(create_user), method)(
            _url(project, issue), {"sessions": [_session(FIRST + timedelta(days=1))]}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert WorkshopSession.objects.get(schedule__issue=issue).starts_at == FIRST

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    def test_workshops_not_offered_in_the_project(self, setup, create_user, method):
        project, issue = setup
        _scheduled(issue, create_user)
        ProjectIssueType.objects.filter(project=project, issue_type=issue.type).delete()

        response = getattr(_token_client(create_user), method)(
            _url(project, issue), {"sessions": [_session(FIRST + timedelta(days=1))]}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert WorkshopSession.objects.get(schedule__issue=issue).starts_at == FIRST

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    def test_a_work_item_that_is_not_a_workshop(self, setup, workspace, create_user, method):
        project, _ = setup
        task = Issue.objects.create(name="Plain task", project=project, workspace=workspace, created_by=create_user)

        response = getattr(_token_client(create_user), method)(
            _url(project, task), {"sessions": [_session()]}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not WorkshopSchedule.objects.filter(issue=task).exists()

    def test_a_workshop_of_another_project_under_this_project_s_url(self, setup, workspace, create_user):
        project, _ = setup
        other = _project(workspace, create_user, identifier="OTH")
        foreign = _workshop(other, create_user, create_user)
        _scheduled(foreign, create_user)
        client = _token_client(create_user)

        read = client.get(_url(project, foreign))
        removed = client.delete(_url(project, foreign))

        assert (read.status_code, removed.status_code) == (404, 404)
        assert WorkshopSchedule.objects.filter(issue=foreign).exists()

    def test_a_workshop_of_another_workspace_is_not_revealed(self, setup, create_user):
        project, _ = setup
        stranger = UserFactory()
        elsewhere = Workspace.objects.create(name="Elsewhere", owner=stranger, slug="elsewhere")
        WorkspaceMember.objects.create(workspace=elsewhere, member=stranger, role=ADMIN)
        foreign_project = _project(elsewhere, stranger, identifier="ELS")
        TrainerProfile.objects.create(workspace=elsewhere, user=stranger)
        foreign = _workshop(foreign_project, stranger, stranger)
        _scheduled(foreign, stranger)
        client = _token_client(create_user)

        under_own_project = client.get(_url(project, foreign))
        under_its_own_url = client.get(_url(foreign_project, foreign))
        removed = client.delete(_url(foreign_project, foreign))

        assert under_own_project.status_code == status.HTTP_404_NOT_FOUND
        assert under_its_own_url.status_code == status.HTTP_403_FORBIDDEN
        assert removed.status_code == status.HTTP_403_FORBIDDEN
        assert WorkshopSchedule.objects.filter(issue=foreign).exists()

    def test_a_workshop_without_a_schedule_reads_as_not_found(self, setup, create_user):
        project, issue = setup

        response = _token_client(create_user).get(_url(project, issue))

        assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Validation and conflicts -------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestValidation:
    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ({"sessions": []}, "A Workshop requires between 1 and 50 sessions."),
            (
                {"sessions": [_session(FIRST + timedelta(days=day)) for day in range(51)]},
                "A Workshop requires between 1 and 50 sessions.",
            ),
            ({"sessions": ["9:00"]}, "Session 1 must be an object."),
            (
                {"sessions": [{"starts_at": "2027-01-12T08:00:00", "ends_at": "2027-01-12T12:00:00"}]},
                "Session 1 requires a valid timezone-aware range.",
            ),
            (
                {"sessions": [{"starts_at": 1736668800, "ends_at": 1736683200}]},
                "Session 1 requires a valid timezone-aware range.",
            ),
            (
                {"sessions": [{"starts_at": "2027-01-32T08:00:00Z", "ends_at": "2027-01-32T12:00:00Z"}]},
                "Session 1 requires a valid timezone-aware range.",
            ),
            ({"sessions": [_session(hours=24 * 8)]}, "Session 1 may not exceed seven days."),
            (
                {"sessions": [_session(preparation_minutes=2000)]},
                "Session 1: preparation_minutes must be between 0 and 1440.",
            ),
            ({"sessions": [_session(trainer_ids=["not-a-uuid"])]}, "Session 1 contains an invalid trainer ID."),
            (
                {"sessions": [_session(id="00000000-0000-0000-0000-000000000001")]},
                "Session IDs must be unique and belong to this Workshop.",
            ),
        ],
    )
    def test_an_invalid_schedule_is_refused_with_the_app_s_message(self, setup, create_user, body, message):
        project, issue = setup

        response = _token_client(create_user).put(_url(project, issue), body, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": message}
        assert not WorkshopSchedule.objects.filter(issue=issue).exists()

    def test_a_trainer_who_is_not_an_assignee_is_refused(self, setup, workspace, create_user):
        project, issue = setup
        other = _person(workspace, project, MEMBER)
        TrainerProfile.objects.create(workspace=workspace, user=other)

        response = _token_client(create_user).put(
            _url(project, issue), {"sessions": [_session(trainer=other)]}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "Every trainer in session 1 must be an active Workshop assignee."}

    def test_a_session_on_top_of_another_workshop_is_a_conflict(self, setup, create_user):
        project, issue = setup
        taken = _workshop(project, create_user, create_user)
        _scheduled(taken, create_user)

        response = _token_client(create_user).put(
            _url(project, issue), {"sessions": [_session(FIRST + timedelta(hours=1))]}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "collides" in response.data["error"]
        assert not WorkshopSchedule.objects.filter(issue=issue).exists()

    def test_one_trainer_in_two_sessions_at_once_is_a_conflict(self, setup, create_user):
        project, issue = setup

        response = _token_client(create_user).put(
            _url(project, issue), {"sessions": [_session(), _session(FIRST + timedelta(hours=2))]}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "two places at once" in response.data["error"]


# --- History, audit and idempotence -----------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
class TestHistory:
    def test_scheduling_rescheduling_and_removal_are_recorded_and_audited(self, setup, create_user, run_activity):
        project, issue = setup
        client = _token_client(create_user)
        url = _url(project, issue)

        first = run_activity(client.put, url, {"sessions": [_session()]}, format="json")
        moved = run_activity(
            client.put,
            url,
            {"sessions": [_session(FIRST + timedelta(days=7), id=first.data["sessions"][0]["id"])]},
            format="json",
        )
        removed = run_activity(client.delete, url)

        assert (first.status_code, moved.status_code, removed.status_code) == (200, 200, 204)
        assert moved.data["sessions"][0]["id"] == first.data["sessions"][0]["id"]
        rows = list(
            IssueActivity.objects.filter(issue=issue, field="workshop_schedule")
            .order_by("created_at")
            .values_list("verb", "new_value", "actor_id")
        )
        assert rows == [
            ("created", "2027-01-12 08:00–12:00 (UTC)", create_user.id),
            ("updated", "2027-01-19 08:00–12:00 (UTC)", create_user.id),
            ("deleted", "", create_user.id),
        ]
        assert list(
            CapacityAuditEvent.objects.filter(issue_id=issue.id).order_by("created_at").values_list("action", flat=True)
        ) == [
            CapacityAuditEvent.Action.WORKSHOP_UPDATED,
            CapacityAuditEvent.Action.WORKSHOP_UPDATED,
            CapacityAuditEvent.Action.WORKSHOP_REMOVED,
        ]

    def test_the_change_is_queued_for_notifications_like_any_other_field(
        self, setup, create_user, django_capture_on_commit_callbacks
    ):
        project, issue = setup

        with (
            mock.patch.object(issue_activity, "delay") as queued,
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = _token_client(create_user).put(_url(project, issue), {"sessions": [_session()]}, format="json")

        assert response.status_code == status.HTTP_200_OK
        schedule_calls = [
            call.kwargs for call in queued.call_args_list if call.kwargs["type"] == "workshop_schedule.activity.updated"
        ]
        assert len(schedule_calls) == 1
        assert schedule_calls[0]["notification"] is True
        assert schedule_calls[0]["issue_id"] == str(issue.id)

    def test_sending_the_same_sessions_again_changes_nothing(self, setup, create_user, run_activity):
        project, issue = setup
        client = _token_client(create_user)
        body = {"sessions": [_session(), _session(FIRST + timedelta(days=1))]}

        first = run_activity(client.put, _url(project, issue), body, format="json")
        again = run_activity(client.put, _url(project, issue), body, format="json")

        assert (first.status_code, again.status_code) == (200, 200)
        strip = [{k: v for k, v in s.items() if k != "id"} for s in first.data["sessions"]]
        assert [{k: v for k, v in s.items() if k != "id"} for s in again.data["sessions"]] == strip
        assert WorkshopSession.objects.filter(schedule__issue=issue).count() == 2
        assert IssueActivity.objects.filter(issue=issue, field="workshop_schedule").count() == 1

    def test_a_failed_write_leaves_the_schedule_and_history_alone(self, setup, create_user, run_activity):
        project, issue = setup
        _scheduled(issue, create_user)

        response = run_activity(
            _token_client(create_user).put, _url(project, issue), {"sessions": [_session(hours=-1)]}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert WorkshopSession.objects.get(schedule__issue=issue).starts_at == FIRST
        assert not IssueActivity.objects.filter(issue=issue, field="workshop_schedule").exists()
        assert not CapacityAuditEvent.objects.filter(issue_id=issue.id).exists()
