# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Writing and removing a Workshop's sessions, for every API surface.

The app's schedule editor and the public API share these two functions, so a
session is validated, checked for collisions, synced to the calendar, recorded
in the work item's history and allowed to move the checklist's dates the same
way whichever door it came through. Both expect to run inside a transaction and
raise `WorkshopScheduleError` for anything the caller should answer with an
error; nothing is written when they do.
"""

import json
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from plane.db.models import Issue, IssueType
from plane.ext.capacity.calendar_sync import enqueue, mark_sessions_absent, reconcile_session
from plane.ext.models import TrainerProfile, WorkshopSchedule, WorkshopSession
from plane.ext.services.workshop_checklist import backfill_target_dates, workshop_days, workshop_timezone
from plane.ext.services.workshop_properties import delivering_trainer_ids
from plane.utils.host import base_host

ACTIVITY_FIELD = "workshop_schedule"
MAX_SESSIONS = 50


class WorkshopScheduleError(Exception):
    """A refusal, with a stable machine `code` and the values its message names.

    `message` is the English sentence callers have always shown; `code` and
    `params` let a client word it itself. Both routes answer with
    `as_response_body()`. The codes are part of the API: see
    docs/capacity-planner.md.
    """

    def __init__(self, message, status_code=400, *, code, params=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.params = params or {}

    def as_response_body(self):
        return {"error": self.message, "code": self.code, "params": self.params}


def describe_sessions(issue, sessions):
    """The sessions as a person reads them, for the work item's history.

    Each session as its local start and end in the workshop's zone, which is
    named once at the end: "2027-01-12 09:00–17:00, 2027-01-13 09:00–13:00
    (Europe/Warsaw)". A session that crosses midnight names both days. Empty for
    no sessions.
    """
    rows = sorted(((session.starts_at, session.ends_at) for session in sessions), key=lambda row: row[0])
    if not rows:
        return ""
    zone = workshop_timezone(issue)
    parts = []
    for starts_at, ends_at in rows:
        start, end = starts_at.astimezone(zone), ends_at.astimezone(zone)
        if start.date() == end.date():
            parts.append(f"{start:%Y-%m-%d %H:%M}–{end:%H:%M}")
        else:
            parts.append(f"{start:%Y-%m-%d %H:%M} – {end:%Y-%m-%d %H:%M}")
    return f"{', '.join(parts)} ({zone.key})"


def _record_activity(issue, *, old_value, new_value, actor, request):
    """One `workshop_schedule` history entry, unless nothing changed."""
    if old_value == new_value:
        return
    # Imported here, not at module scope: `plane.app.serializers` imports
    # `plane.ext.services`, and the task imports the serializers back.
    from plane.bgtasks.issue_activities_task import issue_activity

    kwargs = {
        "type": "workshop_schedule.activity.updated",
        "requested_data": json.dumps({"sessions": new_value}),
        "current_instance": json.dumps({"sessions": old_value}),
        "issue_id": str(issue.id),
        "actor_id": str(actor.id),
        "project_id": str(issue.project_id),
        "epoch": int(timezone.now().timestamp()),
        "notification": True,
        "origin": base_host(request=request, is_app=True) if request is not None else None,
    }
    transaction.on_commit(lambda: issue_activity.delay(**kwargs))


def current_sessions(issue):
    schedule = WorkshopSchedule.objects.filter(issue=issue).first()
    if schedule is None:
        return []
    sessions = list(schedule.sessions.all())
    # A schedule from before sessions existed is one session in its own columns.
    return sessions or [schedule]


def record_schedule_change(issue, *, before, actor, request=None):
    """Record the Workshop's sessions now against `before` (a `describe_sessions` text).

    For paths that write sessions themselves, such as the planner, so their
    changes reach the history the same way the editor's do.
    """
    _record_activity(
        issue,
        old_value=before,
        new_value=describe_sessions(issue, current_sessions(issue)),
        actor=actor,
        request=request,
    )


def _parse_instant(value):
    """A datetime from a JSON value, or None for anything that is not one.

    `parse_datetime` raises on a value that is not a string and on a well-formed
    one naming a date that does not exist (the 32nd of January), both of which a
    JSON body can send as easily as a malformed string.
    """
    if not isinstance(value, str):
        return None
    try:
        return parse_datetime(value)
    except ValueError:
        return None


def _parse_sessions(data, *, default_trainer_ids, active_trainers):
    raw_sessions = data.get("sessions") if isinstance(data, dict) else None
    if raw_sessions is None:
        raw_sessions = [data]
    if not isinstance(raw_sessions, list) or not 1 <= len(raw_sessions) <= MAX_SESSIONS:
        raise WorkshopScheduleError(
            f"A Workshop requires between 1 and {MAX_SESSIONS} sessions.",
            code="session_count",
            params={"max": MAX_SESSIONS},
        )

    parsed_sessions = []
    for position, item in enumerate(raw_sessions):
        number = {"session": position + 1}
        if not isinstance(item, dict):
            raise WorkshopScheduleError(
                f"Session {position + 1} must be an object.", code="invalid_session", params=number
            )
        starts_at = _parse_instant(item.get("starts_at"))
        ends_at = _parse_instant(item.get("ends_at"))
        if (
            not starts_at
            or not ends_at
            or timezone.is_naive(starts_at)
            or timezone.is_naive(ends_at)
            or starts_at >= ends_at
        ):
            raise WorkshopScheduleError(
                f"Session {position + 1} requires a valid timezone-aware range.", code="invalid_range", params=number
            )
        if ends_at - starts_at > timedelta(days=7):
            raise WorkshopScheduleError(
                f"Session {position + 1} may not exceed seven days.", code="too_long", params=number
            )
        values = {}
        for field in ("preparation_minutes", "travel_before_minutes", "travel_after_minutes"):
            try:
                value = int(item.get(field, 0))
            except (TypeError, ValueError):
                raise WorkshopScheduleError(
                    f"Session {position + 1}: {field} must be an integer.",
                    code="invalid_buffer",
                    params={**number, "field": field},
                ) from None
            if not 0 <= value <= 1440:
                raise WorkshopScheduleError(
                    f"Session {position + 1}: {field} must be between 0 and 1440.",
                    code="invalid_buffer",
                    params={**number, "field": field},
                )
            values[field] = value
        raw_trainer_ids = item.get("trainer_ids", default_trainer_ids)
        if not isinstance(raw_trainer_ids, list) or not raw_trainer_ids:
            raise WorkshopScheduleError(
                f"Session {position + 1} requires at least one trainer.", code="session_no_trainer", params=number
            )
        try:
            trainer_ids = {UUID(str(value)) for value in raw_trainer_ids}
        except (TypeError, ValueError, AttributeError):
            raise WorkshopScheduleError(
                f"Session {position + 1} contains an invalid trainer ID.", code="invalid_trainer_id", params=number
            ) from None
        if not trainer_ids.issubset(active_trainers):
            raise WorkshopScheduleError(
                f"Every trainer in session {position + 1} must be an active Workshop assignee.",
                code="trainer_not_assignee",
                params=number,
            )
        try:
            session_id = str(UUID(str(item["id"]))) if item.get("id") else None
        except (ValueError, TypeError):
            raise WorkshopScheduleError(
                "A session ID must be a UUID.", code="invalid_session_id", params=number
            ) from None
        parsed_sessions.append(
            {"id": session_id, "starts_at": starts_at, "ends_at": ends_at, "trainer_ids": trainer_ids, **values}
        )
    return parsed_sessions


def replace_workshop_schedule(*, issue, data, actor, request=None):
    """Make the Workshop's sessions exactly those in `data`.

    Returns its schedule, and what `backfill_target_dates` did to the checklist.

    `data` is the request body: `{"sessions": [...]}`, or a single session
    object. A session with an `id` updates that stored session; one without is
    new; stored sessions not named are removed and their calendar invitations
    withdrawn. A session without `trainer_ids` gets the Workshop's trainers.
    """
    if not issue.type_id or issue.type.system_key != IssueType.SystemKey.WORKSHOP:
        raise WorkshopScheduleError("Only Workshop work items may be scheduled.", code="not_workshop")
    assignees = set(issue.issue_assignee.values_list("assignee_id", flat=True))
    if not assignees:
        raise WorkshopScheduleError("A Workshop requires at least one trainer.", code="no_trainer")
    # Whom a session gets when it does not name anybody: the work item's
    # trainer property, which is where the coordinator says who delivers this
    # training. A workshop from before the property falls back to its
    # assignees, which is what the property will hold once anybody edits it.
    default_trainer_ids = [value for value in delivering_trainer_ids(issue) if value in assignees] or list(assignees)
    active_trainers = set(
        TrainerProfile.objects.filter(
            workspace_id=issue.workspace_id, user_id__in=assignees, status=TrainerProfile.Status.ACTIVE
        ).values_list("user_id", flat=True)
    )
    if assignees - active_trainers:
        raise WorkshopScheduleError("Every Workshop assignee must be an active trainer.", code="inactive_assignee")

    parsed_sessions = _parse_sessions(data, default_trainer_ids=default_trainer_ids, active_trainers=active_trainers)

    # Overlap is checked here too, not only in the planner.
    #
    # Three paths create sessions -- the planner, this editor and the
    # calendar import -- and until now only the planner asked whether the
    # trainer was already taken. A coordinator could place a session straight
    # on top of another coordinator's hold or workshop, and the resulting row
    # then blocked everybody else through the very check it had skipped.
    #
    # Deliberately the database-only question the planner already asks, not a
    # Google read: this editor has never talked to Google, and making it do
    # so would give editing a workshop a new way to fail that has nothing to
    # do with the edit. Google availability stays the planner's concern, at
    # the point where time is actually being taken.
    #
    # Imported late: the check lives with the planner's views, which import
    # this module.
    from plane.ext.views.capacity import _schedule_conflict

    conflict = _schedule_conflict(issue=issue, parsed_sessions=parsed_sessions, now=timezone.now())
    if conflict:
        raise conflict

    # Use the planner's lock order: trainer profiles, then the parent issue.
    list(
        TrainerProfile.objects.select_for_update()
        .filter(workspace_id=issue.workspace_id, user_id__in=active_trainers)
        .order_by("id")
    )
    Issue.objects.select_for_update().get(pk=issue.pk)
    existing = {str(session.id): session for session in WorkshopSession.objects.filter(schedule__issue=issue)}
    retained = [item["id"] for item in parsed_sessions if item["id"]]
    if len(retained) != len(set(retained)) or any(session_id not in existing for session_id in retained):
        raise WorkshopScheduleError("Session IDs must be unique and belong to this Workshop.", code="unknown_session")
    before = describe_sessions(issue, current_sessions(issue))
    days_before = workshop_days(issue)

    first = parsed_sessions[0]
    schedule, _ = WorkshopSchedule.objects.update_or_create(
        issue=issue,
        defaults={
            "starts_at": first["starts_at"],
            "ends_at": first["ends_at"],
            "preparation_minutes": first["preparation_minutes"],
            "travel_before_minutes": first["travel_before_minutes"],
            "travel_after_minutes": first["travel_after_minutes"],
        },
    )
    # Collect before deleting: afterwards there is nothing left to
    # enumerate, and these are exactly the sessions whose invitations still
    # have to be withdrawn from the calendar.
    departing = list(schedule.sessions.exclude(id__in=retained).values_list("id", flat=True))
    schedule.sessions.exclude(id__in=retained).delete(soft=False)
    # Move retained positions aside before reordering under the unique constraint.
    schedule.sessions.update(position=F("position") + 1000)
    touched = []
    for position, values in enumerate(parsed_sessions):
        trainer_ids = values.pop("trainer_ids")
        session_id = values.pop("id")
        if session_id:
            session = existing[session_id]
            for field, value in values.items():
                setattr(session, field, value)
            session.position = position
            session.save(update_fields=[*values, "position", "updated_at"])
        else:
            session = WorkshopSession.objects.create(schedule=schedule, position=position, **values)
        session.trainers.set(trainer_ids)
        touched.extend(reconcile_session(session, actor=actor))
    checklist_dates = backfill_target_dates(issue, before=days_before, actor=actor, request=request)
    touched.extend(mark_sessions_absent(departing, actor=actor))
    enqueue(touched)
    _record_activity(
        issue,
        old_value=before,
        new_value=describe_sessions(issue, schedule.sessions.all()),
        actor=actor,
        request=request,
    )
    return schedule, checklist_dates


def remove_workshop_schedule(*, issue, actor, request=None):
    """Remove the Workshop's sessions and withdraw their invitations.

    Hard deletion: a schedule can be recreated later, and a soft-deleted row
    would keep the one-to-one uniqueness taken. The due dates the schedule gave
    to unfinished checklist tasks go with it; the next schedule sets them again.
    Returns False when there was no schedule.
    """
    Issue.objects.select_for_update().get(pk=issue.pk)
    days_before = workshop_days(issue)
    before = describe_sessions(issue, current_sessions(issue))
    # Name the sessions while they still exist, because the invitations they
    # sent outlive them and have to be withdrawn.
    departing = list(WorkshopSession.objects.filter(schedule__issue=issue).values_list("id", flat=True))
    touched = mark_sessions_absent(departing, actor=actor)
    deleted, _ = WorkshopSchedule.objects.filter(issue=issue).delete(soft=False)
    enqueue(touched)
    if deleted:
        backfill_target_dates(issue, before=days_before, actor=actor, request=request)
    _record_activity(issue, old_value=before, new_value="", actor=actor, request=request)
    return bool(deleted)
