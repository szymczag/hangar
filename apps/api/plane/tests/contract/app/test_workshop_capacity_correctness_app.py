# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Rules the Workshop Planner keeps about time, visibility and lifecycle.

- A trainer's block includes every session's buffers, however far they reach.
- A deleted or archived Workshop takes nobody's time, counts in no workload or
  report, and owes the shared calendar a withdrawal until it is restored.
- Scheduling never assigns somebody who cannot hold work in the project.
- The schedule follows the work item's own guest rule.
- Plans list and payloads cost a fixed number of queries.
"""

from datetime import datetime, timedelta, timezone as dt_timezone
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Issue, Project, ProjectMember, State, WorkspaceMember
from plane.ext.capacity import calculation
from plane.ext.capacity.calendar_sync import event_payload, reconcile_orphans, reconcile_session
from plane.ext.capacity.crypto import encrypt_value
from plane.ext.capacity.training_workload import external_counts, linked_sessions
from plane.ext.capacity.workload import session_workload
from plane.ext.models import (
    GoogleCalendarCredential,
    GoogleTrainingEventLink,
    GoogleTrainingRule,
    TrainerCalendarSelection,
    TrainerProfile,
    WorkshopPlanDraft,
    WorkshopPlanHold,
    WorkshopSchedule,
    WorkshopSession,
    WorkshopSessionCalendarEvent,
)
from plane.ext.services.issue_types import ensure_project_workshop_type
from plane.ext.tasks import prune_training_event_occurrences
from plane.ext.views.capacity import _blocks_conflict
from plane.tests.factories import UserFactory

STARTS = datetime(2026, 11, 3, 9, 0, tzinfo=dt_timezone.utc)
ALL_WEEK = {day: [{"start": "00:00", "end": "23:59"}] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def capacity(settings):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
    return settings


@pytest.fixture
def writeback(capacity):
    capacity.GOOGLE_CALENDAR_WRITEBACK_ENABLED = True
    capacity.CALENDAR_TOKEN_ENCRYPTION_KEYS = (Fernet.generate_key().decode(),)
    return capacity


def _client(user):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    return client, client.get("/auth/get-csrf-token/").data["csrf_token"]


def _project(workspace, owner, *, identifier="TRN", guest_view_all_features=False):
    project = Project.objects.create(
        name=f"Training {identifier}",
        identifier=identifier,
        workspace=workspace,
        created_by=owner,
        guest_view_all_features=guest_view_all_features,
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    return project


def _workshop(project, creator, *, name="NetSec workshop", trainer=None):
    issue = Issue.objects.create(
        name=name,
        project=project,
        workspace=project.workspace,
        type=ensure_project_workshop_type(project),
    )
    # Saving outside a request clears the author, and the guest rule reads it.
    Issue.all_objects.filter(pk=issue.pk).update(created_by=creator)
    if trainer is not None:
        issue.issue_assignee.create(assignee=trainer, project=project, workspace=project.workspace)
    return issue


def _session(issue, trainer, *, starts=STARTS, hours=4, **buffers):
    schedule, _ = WorkshopSchedule.objects.get_or_create(
        issue=issue, defaults={"starts_at": starts, "ends_at": starts + timedelta(hours=hours)}
    )
    session = WorkshopSession.objects.create(
        schedule=schedule,
        position=schedule.sessions.count(),
        starts_at=starts,
        ends_at=starts + timedelta(hours=hours),
        **buffers,
    )
    session.trainers.add(trainer)
    return session


def _archive(issue):
    Issue.all_objects.filter(pk=issue.pk).update(archived_at=timezone.now().date())


def _unarchive(issue):
    Issue.all_objects.filter(pk=issue.pk).update(archived_at=None)


def _soft_delete(issue):
    # The work item's own row, as it looks before the cascade task reaches the
    # schedule: the rule must hold without waiting for it.
    Issue.all_objects.filter(pk=issue.pk).update(deleted_at=timezone.now())


def _conflicts(workspace, profile, start, end):
    return _blocks_conflict(
        workspace=workspace, trainer=profile, blocked_start=start, blocked_end=end, now=timezone.now()
    )


# --- 1. The conflict window covers every buffer ---------------------------


@pytest.mark.contract
@pytest.mark.django_db
def test_a_session_two_days_later_with_long_buffers_still_collides(capacity, workspace, create_user):
    """Preparation and travel before can together reach two days."""
    profile = TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    later = _workshop(project, create_user, trainer=create_user)
    # Its block starts 48 hours before it, so it reaches back into STARTS.
    _session(
        later, create_user, starts=STARTS + timedelta(hours=40), preparation_minutes=1440, travel_before_minutes=1440
    )

    assert _conflicts(workspace, profile, STARTS, STARTS + timedelta(hours=4))
    # And not a minute further than the buffers reach.
    assert not _conflicts(workspace, profile, STARTS - timedelta(hours=12), STARTS - timedelta(hours=8))


@pytest.mark.contract
@pytest.mark.django_db
def test_a_session_a_day_earlier_with_long_travel_after_still_collides(capacity, workspace, create_user):
    profile = TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    earlier = _workshop(project, create_user, trainer=create_user)
    _session(earlier, create_user, starts=STARTS - timedelta(hours=24), hours=2, travel_after_minutes=1440)

    assert _conflicts(workspace, profile, STARTS, STARTS + timedelta(hours=4))
    assert not _conflicts(workspace, profile, STARTS + timedelta(hours=3), STARTS + timedelta(hours=4))


@pytest.mark.contract
@pytest.mark.django_db
def test_the_schedule_editor_applies_the_same_window_and_lifecycle_rules(capacity, workspace, create_user):
    """Schedule edits go through the shared schedule service, which asks the same question."""
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    ahead = timezone.now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=20)
    later = _workshop(project, create_user, trainer=create_user, name="Later")
    _session(
        later, create_user, starts=ahead + timedelta(hours=40), preparation_minutes=1440, travel_before_minutes=1440
    )
    issue = _workshop(project, create_user, trainer=create_user)
    client, csrf = _client(create_user)

    def put():
        return client.put(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/work-items/{issue.id}/workshop-schedule/",
            {"sessions": [{"starts_at": ahead.isoformat(), "ends_at": (ahead + timedelta(hours=4)).isoformat()}]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

    assert put().status_code == status.HTTP_409_CONFLICT

    _archive(later)

    assert put().status_code == status.HTTP_200_OK


# --- 2. Deleted and archived Workshops --------------------------------------
#
# Deleting removes a Workshop. Archiving puts completed work away: what already
# happened stays, and only what still lies ahead is let go.


def _past_and_future(issue, trainer):
    """One session already delivered and one still ahead, a day long each."""
    today = timezone.now().replace(hour=9, minute=0, second=0, microsecond=0)
    past = _session(issue, trainer, starts=today - timedelta(days=20))
    future = _session(issue, trainer, starts=today + timedelta(days=20))
    return past, future


def _block(session):
    return session.starts_at, session.ends_at


@pytest.mark.contract
@pytest.mark.django_db
def test_a_deleted_workshop_takes_no_time_and_counts_nowhere(capacity, workspace, create_user):
    profile = TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, future = _past_and_future(issue, create_user)
    GoogleTrainingEventLink.objects.create(workspace=workspace, trainer=create_user, event_key="past", session=past)
    whole = (past.starts_at - timedelta(days=1), future.ends_at + timedelta(days=1))
    assert _conflicts(workspace, profile, *_block(future))
    assert session_workload(workspace.id, [create_user.id], *whole)[create_user.id]["session_count"] == 2

    _soft_delete(issue)

    assert not _conflicts(workspace, profile, *_block(future))
    assert calculation._workshops(workspace.id, [create_user.id], *whole) == {create_user.id: []}
    assert session_workload(workspace.id, [create_user.id], *whole)[create_user.id] == {
        "workshop_count": 0,
        "session_count": 0,
        "delivery_minutes": 0,
        "buffer_minutes": 0,
    }
    assert linked_sessions(workspace.id, create_user.id, ["past"], *whole) == {}


@pytest.mark.contract
@pytest.mark.django_db
def test_archiving_frees_only_the_time_still_ahead(capacity, workspace, create_user):
    profile = TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, future = _past_and_future(issue, create_user)
    GoogleTrainingEventLink.objects.create(workspace=workspace, trainer=create_user, event_key="past", session=past)
    past_window = (past.starts_at - timedelta(days=1), past.ends_at + timedelta(days=1))

    _archive(issue)

    # Ahead: free again, and gone from the ledger.
    assert not _conflicts(workspace, profile, *_block(future))
    future_window = (future.starts_at - timedelta(days=1), future.ends_at + timedelta(days=1))
    assert calculation._workshops(workspace.id, [create_user.id], *future_window) == {create_user.id: []}
    # Delivered: still in the ledger, the workload and the training report.
    assert calculation._workshops(workspace.id, [create_user.id], *past_window)[create_user.id]
    delivered = session_workload(workspace.id, [create_user.id], *past_window)[create_user.id]
    assert (delivered["workshop_count"], delivered["session_count"]) == (1, 1)
    assert linked_sessions(workspace.id, create_user.id, ["past"], *past_window) == {"past": past.id}


@pytest.mark.contract
@pytest.mark.django_db
def test_an_archived_legacy_schedule_frees_only_the_time_still_ahead(capacity, workspace, create_user):
    """A schedule from before sessions existed follows the same rule."""
    project = _project(workspace, create_user)
    today = timezone.now().replace(hour=9, minute=0, second=0, microsecond=0)
    windows = {}
    for name, starts in (("Delivered", today - timedelta(days=20)), ("Ahead", today + timedelta(days=20))):
        issue = _workshop(project, create_user, trainer=create_user, name=name)
        WorkshopSchedule.objects.create(issue=issue, starts_at=starts, ends_at=starts + timedelta(hours=4))
        _archive(issue)
        windows[name] = (starts - timedelta(days=1), starts + timedelta(days=1))

    assert calculation._workshops(workspace.id, [create_user.id], *windows["Delivered"])[create_user.id]
    assert calculation._workshops(workspace.id, [create_user.id], *windows["Ahead"]) == {create_user.id: []}


def _connected_trainer(workspace, user):
    profile = TrainerProfile.objects.create(workspace=workspace, user=user)
    encrypted, key_id = encrypt_value("trainer@example.test")
    credential = GoogleCalendarCredential.objects.create(
        user=user,
        google_subject=f"subject-{user.id}",
        encrypted_refresh_token=encrypted,
        encrypted_google_email=encrypted,
        encryption_key_id=key_id,
        granted_scopes=["https://www.googleapis.com/auth/calendar.events"],
    )
    TrainerCalendarSelection.objects.create(trainer=profile, credential=credential)
    calendar, calendar_key = encrypt_value("shared@example.test")
    GoogleTrainingRule.objects.get_or_create(
        workspace=workspace,
        label="Shared training calendar",
        defaults={
            "encrypted_calendar_id": calendar,
            "encryption_key_id": calendar_key,
            "writer_credential": credential,
        },
    )
    return profile


def _synced(session):
    for row_id in reconcile_session(session):
        row = WorkshopSessionCalendarEvent.objects.get(pk=row_id)
        row.synced_revision = row.revision
        row.state = WorkshopSessionCalendarEvent.State.SYNCED
        row.save()
    return WorkshopSessionCalendarEvent.objects.get(source_session_id=session.id)


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("retire", [_archive, _soft_delete])
def test_retiring_a_workshop_withdraws_only_invitations_still_ahead(writeback, workspace, create_user, retire):
    """A delivered session's event is the calendar's record of that training."""
    _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, future = (_synced(session) for session in _past_and_future(issue, create_user))
    assert reconcile_orphans() == []

    retire(issue)

    assert reconcile_orphans() == [future.id]
    past.refresh_from_db()
    future.refresh_from_db()
    assert (past.intent, past.state) == (
        WorkshopSessionCalendarEvent.Intent.PRESENT,
        WorkshopSessionCalendarEvent.State.SYNCED,
    )
    assert (future.intent, future.state) == (
        WorkshopSessionCalendarEvent.Intent.ABSENT,
        WorkshopSessionCalendarEvent.State.PENDING,
    )


@pytest.mark.contract
@pytest.mark.django_db
def test_a_delivered_session_whose_rows_lost_their_session_keeps_its_event(writeback, workspace, create_user):
    """Deleting the work item detaches its calendar rows from their sessions.

    Only the row's own dates say whether the training already happened.
    """
    _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, future = (_synced(session) for session in _past_and_future(issue, create_user))
    WorkshopSessionCalendarEvent.objects.update(session=None)

    assert reconcile_orphans() == [future.id]
    past.refresh_from_db()
    assert past.intent == WorkshopSessionCalendarEvent.Intent.PRESENT


@pytest.mark.contract
@pytest.mark.django_db
def test_an_unarchived_workshop_has_only_its_invitations_still_ahead_sent_again(writeback, workspace, create_user):
    _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, future = (_synced(session) for session in _past_and_future(issue, create_user))
    _archive(issue)
    reconcile_orphans()
    # Both withdrawn and settled, as an earlier reconciler would have left them.
    for row in (past, future):
        row.refresh_from_db()
        row.intent = WorkshopSessionCalendarEvent.Intent.ABSENT
        row.synced_revision = row.revision
        row.state = WorkshopSessionCalendarEvent.State.SYNCED
        row.save()

    _unarchive(issue)

    assert reconcile_orphans() == [future.id]
    past.refresh_from_db()
    future.refresh_from_db()
    assert past.intent == WorkshopSessionCalendarEvent.Intent.ABSENT
    assert past.synced_revision == past.revision
    assert future.intent == WorkshopSessionCalendarEvent.Intent.PRESENT
    assert future.state == WorkshopSessionCalendarEvent.State.PENDING
    # Settled: the next pass finds nothing in either direction.
    assert reconcile_orphans() == []


@pytest.mark.contract
@pytest.mark.django_db
def test_archiving_leaves_a_training_in_progress_where_it_is(writeback, workspace, create_user):
    """Archiving on the last day of a training must not erase today's event."""
    profile = _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    now = timezone.now()
    running = _session(issue, create_user, starts=now - timedelta(hours=1), hours=4)
    row = _synced(running)

    _archive(issue)

    assert reconcile_orphans() == []
    row.refresh_from_db()
    assert row.intent == WorkshopSessionCalendarEvent.Intent.PRESENT
    # Still the trainer's time, in the conflict check and the ledger alike.
    assert _conflicts(workspace, profile, now, now + timedelta(hours=1))
    assert calculation._workshops(workspace.id, [create_user.id], now - timedelta(hours=2), now + timedelta(hours=4))[
        create_user.id
    ]


@pytest.mark.contract
@pytest.mark.django_db
def test_a_deleted_workshops_linked_invitation_counts_as_external_training(capacity, workspace, create_user):
    """Not twice: the deleted session is not delivery, so its invitation is."""
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    past, _ = _past_and_future(issue, create_user)
    GoogleTrainingEventLink.objects.create(workspace=workspace, trainer=create_user, event_key="past", session=past)
    window = (past.starts_at - timedelta(days=1), past.ends_at + timedelta(days=1))
    occurrences = [("past", past.starts_at, past.ends_at, "confirmed")]

    def counts():
        linked = linked_sessions(workspace.id, create_user.id, ["past"], *window)
        delivered = session_workload(workspace.id, [create_user.id], *window)[create_user.id]["session_count"]
        return delivered, external_counts(occurrences, linked=linked, start=window[0], end=window[1])

    delivered, external = counts()
    assert (delivered, external["confirmed_sessions"]) == (1, 0)

    _soft_delete(issue)

    delivered, external = counts()
    assert (delivered, external["confirmed_sessions"], external["confirmed_minutes"]) == (0, 1, 240)


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
def test_the_resend_waits_for_a_schedule_edit_holding_the_workshop(writeback, workspace, create_user):
    """An edit removing the trainer holds the work item's lock until it commits.

    The re-send must not act on what it read before that edit finished; it
    leaves the Workshop for the next pass instead.
    """
    import threading

    from django.db import transaction

    _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user, trainer=create_user)
    _, future = (_synced(session) for session in _past_and_future(issue, create_user))
    WorkshopSessionCalendarEvent.objects.filter(pk=future.pk).update(intent=WorkshopSessionCalendarEvent.Intent.ABSENT)
    locked, release = threading.Event(), threading.Event()

    def edit():
        try:
            with transaction.atomic():
                Issue.all_objects.select_for_update().get(pk=issue.pk)
                locked.set()
                release.wait(timeout=30)
        finally:
            connection.close()

    editor = threading.Thread(target=edit)
    editor.start()
    try:
        assert locked.wait(timeout=30)
        assert reconcile_orphans() == []
        future.refresh_from_db()
        assert future.intent == WorkshopSessionCalendarEvent.Intent.ABSENT
    finally:
        release.set()
        editor.join(timeout=30)

    assert reconcile_orphans() == [future.id]


@pytest.mark.contract
def test_a_resent_invitation_asks_google_to_confirm_the_event():
    """The withdrawn event keeps its identifier at Google as a cancelled event."""
    payload = event_payload(
        event_id="hgevent",
        summary="Workshop",
        description="",
        starts_at=STARTS,
        ends_at=STARTS + timedelta(hours=1),
        attendee_email="trainer@example.test",
        session_id=uuid4(),
        workspace_id=uuid4(),
    )

    assert payload["status"] == "confirmed"


@pytest.mark.contract
@pytest.mark.django_db
def test_the_reconciler_costs_the_same_for_one_row_or_many(writeback, workspace, create_user):
    _connected_trainer(workspace, create_user)
    project = _project(workspace, create_user)
    _synced(_session(_workshop(project, create_user, trainer=create_user, name="First"), create_user))
    with CaptureQueriesContext(connection) as one:
        reconcile_orphans()

    for index in range(4):
        issue = _workshop(project, create_user, trainer=create_user, name=f"Workshop {index}")
        _synced(_session(issue, create_user, starts=STARTS + timedelta(days=index + 1)))
    with CaptureQueriesContext(connection) as many:
        reconcile_orphans()

    assert len(many) == len(one)


# --- 3. Scheduling never assigns somebody who cannot hold work ---------------


def _plan_for(client, csrf, workspace, trainer, issue):
    response = client.post(
        f"/api/workspaces/{workspace.slug}/capacity/plans/",
        {
            "title": "Training",
            "duration_minutes": 60,
            "trainer_ids": [str(trainer.id)],
            "issue_id": str(issue.id),
        },
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert response.status_code == status.HTTP_201_CREATED, response.data
    return response.data


def _future_monday_at_ten():
    today = timezone.localdate()
    monday = today + timedelta(days=(7 - today.weekday()) or 7)
    return f"{monday.isoformat()}T10:00:00Z"


def _readable_calendar(monkeypatch):
    from plane.ext.capacity import booking

    monkeypatch.setattr(booking, "_google_busy", lambda *args, **kwargs: ([], "connected", "fresh"))


@pytest.mark.contract
@pytest.mark.django_db
def test_scheduling_refuses_a_trainer_who_cannot_hold_work_in_the_project(
    capacity, workspace, create_user, monkeypatch
):
    _readable_calendar(monkeypatch)
    trainer = UserFactory()
    WorkspaceMember.objects.create(workspace=workspace, member=trainer, role=15)
    TrainerProfile.objects.create(workspace=workspace, user=trainer, weekly_schedule=ALL_WEEK)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user)
    client, csrf = _client(create_user)
    plan = _plan_for(client, csrf, workspace, trainer, issue)
    url = f"/api/workspaces/{workspace.slug}/capacity/plans/{plan['id']}/schedule/"
    body = {
        "revision": plan["revision"],
        "trainer_id": str(trainer.id),
        "workshop_starts_at": _future_monday_at_ten(),
        "idempotency_key": str(uuid4()),
    }

    refused = client.post(url, body, format="json", HTTP_X_CSRFTOKEN=csrf)

    assert refused.status_code == status.HTTP_409_CONFLICT
    assert refused.data["unassignable_trainer_ids"] == [str(trainer.id)]
    assert not WorkshopSession.objects.exists()
    assert not issue.issue_assignee.exists()

    # A guest of the project cannot hold work either.
    membership = ProjectMember.objects.create(project=project, member=trainer, workspace=workspace, role=5)
    assert (
        client.post(url, {**body, "idempotency_key": str(uuid4())}, format="json", HTTP_X_CSRFTOKEN=csrf).status_code
        == 409
    )

    membership.role = 15
    membership.save()
    accepted = client.post(url, {**body, "idempotency_key": str(uuid4())}, format="json", HTTP_X_CSRFTOKEN=csrf)

    assert accepted.status_code == status.HTTP_201_CREATED, accepted.data
    assert issue.issue_assignee.filter(assignee=trainer).exists()


# --- 4. Guests and replays ----------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
def test_the_schedule_follows_the_work_items_guest_rule(capacity, workspace, create_user):
    guest = UserFactory()
    WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
    restricted = _project(workspace, create_user, identifier="RST")
    open_project = _project(workspace, create_user, identifier="OPN", guest_view_all_features=True)
    for project in (restricted, open_project):
        ProjectMember.objects.create(project=project, member=guest, workspace=workspace, role=5)
    hidden = _workshop(restricted, create_user, name="Somebody else's")
    own = _workshop(restricted, guest, name="The guest's own")
    shown = _workshop(open_project, create_user, name="Open project")
    for issue in (hidden, own, shown):
        _session(issue, create_user, starts=STARTS + timedelta(days=len(issue.name)))
    client, _ = _client(guest)

    def get(issue):
        return client.get(
            f"/api/workspaces/{workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/workshop-schedule/"
        )

    assert get(hidden).status_code == status.HTTP_403_FORBIDDEN
    assert get(own).status_code == status.HTTP_200_OK
    assert get(shown).status_code == status.HTTP_200_OK


@pytest.mark.contract
@pytest.mark.django_db
def test_replaying_a_booking_requires_member_role(capacity, workspace, create_user, monkeypatch):
    _readable_calendar(monkeypatch)
    TrainerProfile.objects.create(workspace=workspace, user=create_user, weekly_schedule=ALL_WEEK)
    project = _project(workspace, create_user)
    issue = _workshop(project, create_user)
    client, csrf = _client(create_user)
    plan = _plan_for(client, csrf, workspace, create_user, issue)
    url = f"/api/workspaces/{workspace.slug}/capacity/plans/{plan['id']}/schedule/"
    body = {
        "revision": plan["revision"],
        "trainer_id": str(create_user.id),
        "workshop_starts_at": _future_monday_at_ten(),
        "idempotency_key": str(uuid4()),
    }
    assert client.post(url, body, format="json", HTTP_X_CSRFTOKEN=csrf).status_code == status.HTTP_201_CREATED
    assert client.post(url, body, format="json", HTTP_X_CSRFTOKEN=csrf).status_code == status.HTTP_200_OK

    ProjectMember.objects.filter(project=project, member=create_user).update(role=5)

    assert client.post(url, body, format="json", HTTP_X_CSRFTOKEN=csrf).status_code == status.HTTP_404_NOT_FOUND


# --- 5. Locks, query counts and expired reservations -------------------------


def _plan(workspace, owner, title):
    return WorkshopPlanDraft.objects.create(
        workspace=workspace, owner=owner, title=title, duration_minutes=60, trainer_ids=[str(owner.id)]
    )


@pytest.mark.contract
@pytest.mark.django_db
def test_editing_a_reserved_plan_locks_it_like_a_full_edit(capacity, workspace, create_user):
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    plan = _plan(workspace, create_user, "Training")
    client, csrf = _client(create_user)

    with CaptureQueriesContext(connection) as queries:
        response = client.patch(
            f"/api/workspaces/{workspace.slug}/capacity/plans/{plan.id}/",
            {"revision": plan.revision, "title": "Renamed"},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

    assert response.status_code == status.HTTP_200_OK, response.data
    assert any(
        "FOR UPDATE" in query["sql"] and 'FROM "ext_workshop_plan_drafts"' in query["sql"]
        for query in queries.captured_queries
    )


def _plan_with_history(workspace, owner, project, index):
    plan = _plan(workspace, owner, f"Plan {index}")
    issue = _workshop(project, owner, trainer=owner, name=f"Workshop {index}")
    session = _session(issue, owner, starts=STARTS + timedelta(days=index))
    session.source_plan = plan
    session.save(update_fields=["source_plan"])
    WorkshopPlanHold.objects.create(
        draft=plan,
        workspace=workspace,
        trainer=owner,
        workshop_starts_at=STARTS + timedelta(days=index, hours=6),
        workshop_ends_at=STARTS + timedelta(days=index, hours=7),
        blocked_starts_at=STARTS + timedelta(days=index, hours=6),
        blocked_ends_at=STARTS + timedelta(days=index, hours=7),
        expires_at=timezone.now() + timedelta(hours=72),
    )
    return plan


@pytest.mark.contract
@pytest.mark.django_db
def test_listing_plans_costs_the_same_for_one_plan_or_many(capacity, workspace, create_user):
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    project = _project(workspace, create_user)
    _plan_with_history(workspace, create_user, project, 0)
    client, _ = _client(create_user)
    url = f"/api/workspaces/{workspace.slug}/capacity/plans/"
    with CaptureQueriesContext(connection) as one:
        first = client.get(url)

    for index in range(1, 5):
        _plan_with_history(workspace, create_user, project, index)
    with CaptureQueriesContext(connection) as many:
        response = client.get(url)

    assert first.status_code == response.status_code == status.HTTP_200_OK
    assert len(response.data["results"]) == 5
    assert all(row["hold"] and row["last_session"] for row in response.data["results"])
    assert len(many) == len(one)


@pytest.mark.contract
@pytest.mark.django_db
def test_the_plans_list_is_paginated(capacity, workspace, create_user):
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    for index in range(3):
        _plan(workspace, create_user, f"Plan {index}")
    client, _ = _client(create_user)
    url = f"/api/workspaces/{workspace.slug}/capacity/plans/"

    default = client.get(url).data
    first = client.get(url, {"limit": 2}).data
    rest = client.get(url, {"limit": 2, "offset": 2}).data

    assert (len(default["results"]), default["count"], default["next_offset"]) == (3, 3, None)
    assert (len(first["results"]), first["count"], first["next_offset"]) == (2, 3, 2)
    assert (len(rest["results"]), rest["next_offset"]) == (1, None)
    assert {row["id"] for row in first["results"] + rest["results"]} == {row["id"] for row in default["results"]}
    assert client.get(url, {"limit": 1000}).status_code == status.HTTP_200_OK
    for bad in ({"limit": 0}, {"limit": "many"}, {"offset": -1}):
        assert client.get(url, bad).status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.contract
@pytest.mark.django_db
def test_the_daily_prune_releases_expired_reservations(capacity, workspace, create_user):
    plan = _plan(workspace, create_user, "Training")
    now = timezone.now()

    def hold(expires_at):
        return WorkshopPlanHold.objects.create(
            draft=plan,
            workspace=workspace,
            trainer=create_user,
            workshop_starts_at=STARTS,
            workshop_ends_at=STARTS + timedelta(hours=1),
            blocked_starts_at=STARTS,
            blocked_ends_at=STARTS + timedelta(hours=1),
            expires_at=expires_at,
        )

    expired, live = hold(now - timedelta(minutes=1)), hold(now + timedelta(hours=1))

    prune_training_event_occurrences()

    expired.refresh_from_db()
    live.refresh_from_db()
    assert expired.status == WorkshopPlanHold.Status.RELEASED
    assert live.status == WorkshopPlanHold.Status.ACTIVE


# --- 6. The Workshop picker ---------------------------------------------------


@pytest.mark.contract
@pytest.mark.django_db
def test_the_picker_finds_a_workshop_by_its_reference(capacity, workspace, create_user):
    project = _project(workspace, create_user, identifier="NET")
    issue = _workshop(project, create_user, name="Firewall basics")
    _workshop(project, create_user, name="Something else")
    client, _ = _client(create_user)
    url = f"/api/workspaces/{workspace.slug}/capacity/workshops/"

    for query in (
        f"NET-{issue.sequence_id}",
        f"net-{issue.sequence_id}",
        str(issue.sequence_id),
        f"#{issue.sequence_id}",
    ):
        assert [row["id"] for row in client.get(url, {"query": query}).data["results"]] == [str(issue.id)], query
    assert client.get(url, {"query": f"OTHER-{issue.sequence_id}"}).data["results"] == []
    # Longer than any reference: searched by name only.
    assert client.get(url, {"query": "0" * 2000}).data["results"] == []


@pytest.mark.contract
@pytest.mark.django_db
def test_the_picker_offers_only_workshops_that_can_be_scheduled(capacity, workspace, create_user):
    mine = _project(workspace, create_user, identifier="MIN")
    guest_project = _project(workspace, UserFactory(), identifier="GST")
    ProjectMember.objects.create(project=guest_project, member=create_user, workspace=workspace, role=5)
    offered = _workshop(mine, create_user, name="Offered")
    _archive(_workshop(mine, create_user, name="Archived"))
    _soft_delete(_workshop(mine, create_user, name="Deleted"))
    _workshop(guest_project, create_user, name="Guest project")
    client, _ = _client(create_user)

    results = client.get(f"/api/workspaces/{workspace.slug}/capacity/workshops/").data["results"]

    assert [row["id"] for row in results] == [str(offered.id)]
