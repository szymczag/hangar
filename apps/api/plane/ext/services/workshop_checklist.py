# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Turning a checklist template into a Workshop's subtasks.

Subtasks are created one at a time through `Issue.objects.create()` rather than
`bulk_create`. That is deliberate: `Issue.save()` takes the project advisory
lock, allocates `sequence_id` and `sort_order`, derives `description_stripped`
and writes the `IssueSequence` row. `bulk_create` skips all of it, which is why
the bulk copy path (`plane.ext.services.work_item_copy`) has to reimplement the
whole ceremony by hand. A checklist is at most a few dozen rows, so paying for
one INSERT each buys correctness for free.
"""

import json
import logging
from datetime import date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max, Min
from django.utils import timezone

from plane.db.models import Issue, IssueAssignee, IssueType, ProjectMember, State, StateGroup, User
from plane.ext.services.workshop_properties import delivering_trainer_ids
from plane.ext.models import (
    TrainerProfile,
    WorkshopChecklistOrigin,
    WorkshopChecklistTemplate,
    WorkshopRoleMember,
    WorkshopSchedule,
)
from plane.ext.services.work_items import project_default_issue_type, validate_work_item_assignment
from plane.utils.host import base_host

# The role floor an assignee must clear, matching IssueCreateSerializer. A guest
# can be a member of the project without being assignable work.
ASSIGNABLE_ROLE = 15

# "The workspace's default", as opposed to None, which is "no checklist".
DEFAULT_TEMPLATE = object()

logger = logging.getLogger(__name__)


def _zone(name):
    try:
        return ZoneInfo(name) if name else None
    except (ValueError, ZoneInfoNotFoundError):
        return None


def workshop_timezone(issue):
    """The zone a workshop's dates are read in.

    A due date is a local calendar day, so "seven days before" has to be counted
    in a zone, not in UTC. The project's time zone comes first: it is the one
    setting that belongs to the work rather than to one of the people on it, so
    the checklist does not change its dates when the trainers change. Only when
    the project has no usable zone does the workshop's trainer with the lowest
    profile id decide, through their profile (which already resolves to the
    connected Google calendar's zone when there is one). UTC is the last resort.
    """
    from plane.ext.capacity.timezones import trainer_timezone

    zone = _zone(getattr(issue.project, "timezone", None))
    if zone is not None:
        return zone
    trainer = (
        TrainerProfile.objects.filter(
            workspace_id=issue.workspace_id,
            user_id__in=delivering_trainer_ids(issue),
            status=TrainerProfile.Status.ACTIVE,
        )
        .select_related("user")
        .prefetch_related("calendar_selection__credential")
        .order_by("id")
        .first()
    )
    if trainer is not None:
        zone = _zone(trainer_timezone(trainer)[0])
    return zone or ZoneInfo("UTC")


class WorkshopDays(NamedTuple):
    """What a checklist's due dates are counted from: calendar days in the workshop's zone."""

    first: date
    last: date
    today: date


def workshop_days_between(starts_at, ends_at, zone, *, now=None) -> WorkshopDays:
    """The days of a workshop from its first session's start to its last session's end.

    An end at midnight belongs to the day before: nobody is there on the day
    that starts.
    """
    utc_end = ends_at.astimezone(ZoneInfo("UTC"))
    return WorkshopDays(
        first=starts_at.astimezone(zone).date(),
        last=(utc_end - timedelta(microseconds=1)).astimezone(zone).date(),
        today=(now or timezone.now()).astimezone(zone).date(),
    )


def workshop_days(issue) -> WorkshopDays | None:
    """The workshop's days, or `None` while it is unscheduled.

    By time, not by position: sessions can be listed in any order.
    """
    schedule = WorkshopSchedule.objects.filter(issue=issue).first()
    if schedule is None:
        return None
    sessions = schedule.sessions.aggregate(starts_at=Min("starts_at"), ends_at=Max("ends_at"))
    # A schedule from before sessions existed is one session in its own columns.
    starts_at: datetime = sessions["starts_at"] or schedule.starts_at
    ends_at: datetime = sessions["ends_at"] or schedule.ends_at
    return workshop_days_between(starts_at, ends_at, workshop_timezone(issue))


def _counted_date(days, offset_days):
    return (days.last if offset_days > 0 else days.first) + timedelta(days=offset_days)


def target_date_for(days, offset_days):
    """The due date of a checklist task: the one rule, for every route and preview.

    Before and on the day count from the first day, after counts from the last.
    A day that has already passed becomes today, because a task that starts out
    overdue tells nobody what to do first -- unless the workshop itself is over,
    when the task only records what was due.
    """
    if days is None:
        return None
    counted = _counted_date(days, offset_days)
    return days.today if counted < days.today <= days.last else counted


def is_due_today_instead(days, offset_days):
    """Whether `target_date_for` answers today because the real day has passed."""
    return days is not None and target_date_for(days, offset_days) != _counted_date(days, offset_days)


def _assignee_ids(item, *, workshop_trainer_ids, role_members):
    if item.assignee_mode == item.AssigneeMode.FIXED:
        return [item.assignee_id] if item.assignee_id else []
    if item.assignee_mode == item.AssigneeMode.WORKSHOP_TRAINER:
        return list(workshop_trainer_ids)
    if item.assignee_mode == item.AssigneeMode.ROLE:
        # Everyone currently holding the role. A role nobody holds yet leaves the
        # subtask unassigned rather than failing: an empty rota is a staffing
        # question, not a reason to refuse the whole checklist.
        return list(role_members.get(item.role_id, ()))
    return []


def _role_members(items):
    """Current holders of every role the template names, in a single query."""
    role_ids = {item.role_id for item in items if item.role_id}
    if not role_ids:
        return {}
    members = {role_id: [] for role_id in role_ids}
    rows = (
        WorkshopRoleMember.objects.filter(role_id__in=role_ids, deleted_at__isnull=True)
        .order_by("id")
        .values_list("role_id", "member_id")
    )
    for role_id, member_id in rows:
        members[role_id].append(member_id)
    return members


def _assignable(project_id, candidate_ids):
    if not candidate_ids:
        return set()
    return set(
        ProjectMember.objects.filter(
            project_id=project_id,
            member_id__in=candidate_ids,
            role__gte=ASSIGNABLE_ROLE,
            is_active=True,
        ).values_list("member_id", flat=True)
    )


def set_manual_order(issues):
    """Hand the work items' own `sort_order` values out again, ascending in the order given."""
    values = sorted(issue.sort_order for issue in issues)
    if [issue.sort_order for issue in issues] == values:
        return
    for issue, value in zip(issues, values, strict=True):
        issue.sort_order = value
    Issue.objects.bulk_update(issues, ["sort_order"])


@transaction.atomic
def apply_checklist_template(*, template, issue, actor, request=None):
    """Create the template's subtasks under `issue`, skipping ones already there.

    Idempotent by subtask name. Applying a template twice must not double the
    checklist, and applying it again after the template grew should add only
    what is missing -- both are things a coordinator will do by accident and on
    purpose respectively.

    Returns the created issues and the assignees that were dropped because they
    cannot hold work in this project, so the caller can say so rather than
    silently losing an assignment; and how many tasks are due today because
    their own day has passed.
    """
    items = list(template.items.select_related("assignee", "role").order_by("position", "id"))
    if not items:
        return {"created": [], "skipped_assignees": [], "due_today": 0}

    # Serialized per workshop: the automatic application on creation and a
    # coordinator's click can arrive together, and each would otherwise see the
    # other's subtasks as missing. A no-key lock: a type change or an intake
    # accept has already updated this row in the same transaction, which holds
    # that lock, and asking for a full FOR UPDATE would upgrade it and deadlock
    # with anybody already queued to update the row.
    Issue.objects.select_for_update(no_key=True).filter(pk=issue.pk).first()
    existing_names = set(
        Issue.objects.filter(parent_id=issue.id, deleted_at__isnull=True).values_list("name", flat=True)
    )
    # A subtask renamed after it was created still came from its item.
    existing_items = set(
        WorkshopChecklistOrigin.objects.filter(
            issue__parent_id=issue.id, issue__deleted_at__isnull=True, item__isnull=False
        ).values_list("item_id", flat=True)
    )
    # "The workshop's trainer" is whoever the work item's trainer property names;
    # a workshop from before that property falls back to its assignees.
    workshop_trainer_ids = list(
        TrainerProfile.objects.filter(
            workspace_id=issue.workspace_id,
            user_id__in=delivering_trainer_ids(issue),
            status=TrainerProfile.Status.ACTIVE,
        )
        .order_by("id")
        .values_list("user_id", flat=True)
    )

    role_members = _role_members(items)
    requested = set()
    for item in items:
        requested.update(_assignee_ids(item, workshop_trainer_ids=workshop_trainer_ids, role_members=role_members))
    allowed = _assignable(issue.project_id, requested)
    skipped_assignees = sorted(str(value) for value in requested - allowed)

    days = workshop_days(issue)
    default_state = State.objects.filter(project_id=issue.project_id, default=True).first()
    default_type = project_default_issue_type(issue.project_id)
    # Validate once: every child shares the same project, parent and type, so a
    # per-child call would ask the same question a few dozen times.
    validate_work_item_assignment(
        project_id=issue.project_id,
        workspace_id=issue.workspace_id,
        issue_type=default_type,
        parent=issue,
    )

    created = []
    due_today = 0
    created_assignees = {}
    # Last first: lists show the newest work item on top, so the checklist reads in its own order.
    for item in reversed(items):
        if item.title in existing_names or item.id in existing_items:
            continue
        child = Issue.objects.create(
            name=item.title,
            description_html=item.description or "<p></p>",
            parent=issue,
            project_id=issue.project_id,
            workspace_id=issue.workspace_id,
            state=default_state,
            type=default_type,
            target_date=target_date_for(days, item.offset_days),
            created_by=actor,
            updated_by=actor,
        )
        assignee_ids = [
            value
            for value in _assignee_ids(item, workshop_trainer_ids=workshop_trainer_ids, role_members=role_members)
            if value in allowed
        ]
        created_assignees[child.id] = assignee_ids
        if assignee_ids:
            try:
                IssueAssignee.objects.bulk_create(
                    [
                        IssueAssignee(
                            issue=child,
                            assignee_id=assignee_id,
                            project_id=issue.project_id,
                            workspace_id=issue.workspace_id,
                            created_by=actor,
                            updated_by=actor,
                        )
                        for assignee_id in assignee_ids
                    ],
                    batch_size=10,
                )
            except IntegrityError:
                pass
        WorkshopChecklistOrigin.objects.create(
            issue=child,
            workspace_id=issue.workspace_id,
            item=item,
            offset_days=item.offset_days,
            due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM,
            created_by=actor,
            updated_by=actor,
        )
        due_today += is_due_today_instead(days, item.offset_days)
        existing_names.add(item.title)
        created.append(child)

    created.reverse()
    if created:
        set_manual_order(created)
        origin = base_host(request=request, is_app=True)
        slug = issue.workspace.slug

        def announce():
            # Imported here, not at module scope: `plane.app.serializers` imports
            # `plane.ext.services`, and these import the serializers back. At
            # module scope that closes a cycle and the app fails to boot.
            from plane.ext.services.checklist_notices import TASKS_ASSIGNED
            from plane.ext.services.sub_item_copy import queue_created_sub_items
            from plane.ext.tasks import notify_checklist_people

            # Everything creating a task by hand does, except that a person with
            # several tasks is notified once.
            queue_created_sub_items(
                parent=issue,
                result={"created": created, "assignee_ids": created_assignees},
                actor=actor,
                slug=slug,
                origin=origin,
                notification=False,
            )
            notify_checklist_people.delay(
                TASKS_ASSIGNED, str(issue.id), [str(child.id) for child in created], str(actor.id)
            )

        transaction.on_commit(announce)

    return {"created": created, "skipped_assignees": skipped_assignees, "due_today": due_today}


def chosen_checklist_template(workspace_id, template_id):
    """The template a request names with `checklist_template_id`; None when it names none.

    Raises `WorkshopChecklistTemplate.DoesNotExist` for one this workspace does
    not have, and for any while the feature is off.
    """
    if template_id is None:
        return None
    if not settings.GOOGLE_CALENDAR_CAPACITY_ENABLED:
        raise WorkshopChecklistTemplate.DoesNotExist
    return WorkshopChecklistTemplate.objects.get(workspace_id=workspace_id, pk=template_id)


def checklist_report(result):
    """What a client can say about the checklist of a new Workshop; None when none was to be applied."""
    if result is None:
        return None
    return {
        "created": len(result["created"]),
        "skipped_assignees": list(
            User.objects.filter(pk__in=result["skipped_assignees"])
            .order_by("display_name")
            .values_list("display_name", flat=True)
        ),
        "failed": result.get("failed", False),
        "due_today": result["due_today"],
    }


def apply_default_checklist(issue, *, actor, request=None, template=DEFAULT_TEMPLATE):
    """Give a new Workshop its checklist: the workspace's default, or the `template` chosen instead.

    With `template=None` it gets none.

    Called by every route that makes a work item a Workshop -- created in the
    app or through the API, imported from the calendar, or switched to the
    Workshop type -- so the checklist does not depend on which screen was used.
    Applying is idempotent, so a route that also applies it explicitly does not
    double it. Nothing is applied while the item is in intake triage (accepting
    it applies the checklist) or when the actor is not at least a project
    member.

    A checklist is a convenience: a workshop without one is still a workshop.
    A failure here is logged and rolled back to a savepoint, never allowed to
    take the work item down with it. Returns the result of
    `apply_checklist_template` (with `failed` set after a failure), or None when
    there was nothing to apply.
    """
    if template is None or actor is None or not settings.GOOGLE_CALENDAR_CAPACITY_ENABLED:
        return None
    if issue.type_id is None or issue.type.system_key != IssueType.SystemKey.WORKSHOP:
        return None
    # An intake item is not work yet: its checklist comes when it is accepted.
    # And only someone who may create work in the project creates it, so a
    # guest's submission never produces assigned subtasks.
    if issue.state_id and issue.state.group == StateGroup.TRIAGE.value:
        return None
    if not ProjectMember.objects.filter(
        project_id=issue.project_id, member_id=actor.id, role__gte=ASSIGNABLE_ROLE, is_active=True
    ).exists():
        return None
    if template is DEFAULT_TEMPLATE:
        template = (
            WorkshopChecklistTemplate.objects.filter(workspace_id=issue.workspace_id, is_default=True)
            .order_by("created_at", "id")
            .first()
        )
        if template is None:
            return None
    try:
        with transaction.atomic():
            return apply_checklist_template(template=template, issue=issue, actor=actor, request=request)
    except Exception:
        logger.exception("Applying the checklist to workshop %s failed", issue.id)
        return {"created": [], "skipped_assignees": [], "due_today": 0, "failed": True}


def mark_due_dates_manual(issue_ids):
    """Someone set these subtasks' due dates by hand: rescheduling leaves them alone from now on."""
    ids = [issue_id for issue_id in issue_ids if issue_id]
    if not ids:
        return 0
    return WorkshopChecklistOrigin.objects.filter(
        issue_id__in=ids, due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM
    ).update(due_date_source=WorkshopChecklistOrigin.DueDateSource.MANUAL, updated_at=timezone.now())


def backfill_target_dates(issue, *, before, actor, request=None):
    """Make the checklist's dates follow the workshop's days, which were `before` until now.

    Call with the workshop's row locked, after its sessions were written, with
    what `workshop_days` said before that. Subtasks created before the workshop
    was scheduled have no due date; scheduling fills them in, rescheduling moves
    them, and removing the schedule clears them again.

    Two kinds of subtask are left alone. One whose date somebody set by hand
    (`due_date_source`) keeps that decision. A finished one keeps the day it was
    due; if it is reopened, it follows from the next move on.

    A date moves only when the day it is counted from does. Otherwise saving
    another trainer or a later end would turn an overdue task into one due today.

    Every changed date is recorded in the subtask's history as an ordinary due
    date change by `actor`, and the people of these subtasks get one
    notification for the whole move. Returns how many dates changed, and how
    many of those became today because their own day has passed.
    """
    days = workshop_days(issue)
    # Lock first, then read: whoever finished a task or set its date while this
    # waited has decided.
    children = Issue.objects.select_for_update(no_key=True).filter(parent_id=issue.id).order_by("id")
    child_ids = list(children.values_list("id", flat=True))
    origins = (
        WorkshopChecklistOrigin.objects.filter(
            issue_id__in=child_ids, due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM
        )
        .exclude(issue__state__group__in=[StateGroup.COMPLETED.value, StateGroup.CANCELLED.value])
        .select_related("issue")
    )
    was = before[:2] if before else None
    now_is = days[:2] if days else None
    now = timezone.now()
    updated = []
    changes = []
    due_today = 0
    for origin in origins:
        child = origin.issue
        if child.target_date is not None:
            if was == now_is:
                continue
            if was and now_is and origin.offset_days <= 0 and was[0] == now_is[0]:
                continue
        target_date = target_date_for(days, origin.offset_days)
        if child.target_date == target_date:
            continue
        changes.append((str(child.id), child.target_date, target_date))
        due_today += is_due_today_instead(days, origin.offset_days)
        child.target_date = target_date
        child.updated_at = now
        updated.append(child)
    if updated:
        Issue.objects.bulk_update(updated, ["target_date", "updated_at"])

        from plane.bgtasks.issue_activities_task import issue_activity
        from plane.ext.services.checklist_notices import DUE_DATES_CHANGED
        from plane.ext.tasks import notify_checklist_people

        epoch = int(now.timestamp())
        origin_host = base_host(request=request, is_app=True) if request is not None else None
        actor_id = str(actor.id)
        project_id = str(issue.project_id)

        def announce():
            for child_id, old, new in changes:
                issue_activity.delay(
                    type="issue.activity.updated",
                    requested_data=json.dumps({"target_date": str(new) if new else None}),
                    current_instance=json.dumps({"target_date": str(old) if old else None}),
                    issue_id=child_id,
                    actor_id=actor_id,
                    project_id=project_id,
                    epoch=epoch,
                    notification=False,
                    origin=origin_host,
                )
            notify_checklist_people.delay(
                DUE_DATES_CHANGED, str(issue.id), [child_id for child_id, _, _ in changes], actor_id
            )

        transaction.on_commit(announce)
    return {"changed": len(updated), "due_today": due_today}
