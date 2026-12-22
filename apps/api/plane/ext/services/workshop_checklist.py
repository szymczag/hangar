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
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone

from plane.db.models import Issue, IssueAssignee, IssueType, ProjectMember, State, StateGroup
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


def workshop_anchor(issue):
    """When the workshop starts -- its earliest session -- or `None` while it is unscheduled.

    The earliest by time, not the first by position: sessions can be listed in
    any order, and "a week before the workshop" means before it begins.
    """
    schedule = WorkshopSchedule.objects.filter(issue=issue).first()
    if schedule is None:
        return None
    first_session = schedule.sessions.order_by("starts_at", "position").first()
    return first_session.starts_at if first_session else schedule.starts_at


def target_date_for(anchor, offset_days, zone):
    """The local calendar day `offset_days` from the workshop."""
    if anchor is None:
        return None
    return (anchor.astimezone(zone) + timedelta(days=offset_days)).date()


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


@transaction.atomic
def apply_checklist_template(*, template, issue, actor, request=None):
    """Create the template's subtasks under `issue`, skipping ones already there.

    Idempotent by subtask name. Applying a template twice must not double the
    checklist, and applying it again after the template grew should add only
    what is missing -- both are things a coordinator will do by accident and on
    purpose respectively.

    Returns the created issues and the assignees that were dropped because they
    cannot hold work in this project, so the caller can say so rather than
    silently losing an assignment.
    """
    items = list(template.items.select_related("assignee", "role").order_by("position", "id"))
    if not items:
        return {"created": [], "skipped_assignees": []}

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

    anchor = workshop_anchor(issue)
    zone = workshop_timezone(issue)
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
    for item in items:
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
            target_date=target_date_for(anchor, item.offset_days, zone),
            created_by=actor,
            updated_by=actor,
        )
        assignee_ids = [
            value
            for value in _assignee_ids(item, workshop_trainer_ids=workshop_trainer_ids, role_members=role_members)
            if value in allowed
        ]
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
        existing_names.add(item.title)
        created.append(child)

    if created:
        # Imported here, not at module scope: `plane.app.serializers` imports
        # `plane.ext.services`, and this task imports `plane.app.serializers`
        # back. At module scope that closes a cycle and the whole app fails to
        # boot on a partially initialized serializers module.
        from plane.bgtasks.issue_activities_task import issue_activity

        epoch = int(timezone.now().timestamp())
        origin = base_host(request=request, is_app=True) if request is not None else None
        # A subtask that appears from nowhere is a small mystery in a work item's
        # history, so each one announces itself the way a hand-created one would.
        payloads = [
            {
                "issue_id": str(child.id),
                "requested_data": json.dumps({"name": child.name, "parent_id": str(issue.id)}, cls=DjangoJSONEncoder),
            }
            for child in created
        ]
        transaction.on_commit(
            lambda: [
                issue_activity.delay(
                    type="issue.activity.created",
                    requested_data=payload["requested_data"],
                    current_instance=None,
                    issue_id=payload["issue_id"],
                    actor_id=str(actor.id),
                    project_id=str(issue.project_id),
                    epoch=epoch,
                    notification=True,
                    origin=origin,
                )
                for payload in payloads
            ]
        )

    return {"created": created, "skipped_assignees": skipped_assignees}


def apply_default_checklist(issue, *, actor, request=None):
    """Give a new Workshop the workspace's default checklist, if there is one.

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
    `apply_checklist_template`, or None when nothing was applied.
    """
    if actor is None or not settings.GOOGLE_CALENDAR_CAPACITY_ENABLED:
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
        logger.exception("Applying the default checklist to workshop %s failed", issue.id)
        return None


def mark_due_dates_manual(issue_ids):
    """Someone set these subtasks' due dates by hand: rescheduling leaves them alone from now on."""
    ids = [issue_id for issue_id in issue_ids if issue_id]
    if not ids:
        return 0
    return WorkshopChecklistOrigin.objects.filter(
        issue_id__in=ids, due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM
    ).update(due_date_source=WorkshopChecklistOrigin.DueDateSource.MANUAL, updated_at=timezone.now())


def backfill_target_dates(issue, *, actor=None, request=None):
    """Keep the checklist's dates counted from the workshop's current date.

    Subtasks created before the workshop was scheduled have no due date, because
    at that point there was nothing to count from; scheduling fills them in, and
    rescheduling moves them. Only dates the system set are touched
    (`due_date_source == system`): a date someone has since set by hand is their
    decision and is left alone.

    With an `actor`, every changed date is recorded in the subtask's history as
    an ordinary due date change made by that person.
    """
    anchor = workshop_anchor(issue)
    if anchor is None:
        return 0
    zone = workshop_timezone(issue)
    origins = WorkshopChecklistOrigin.objects.filter(
        issue__parent_id=issue.id,
        issue__deleted_at__isnull=True,
        due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM,
    ).select_related("issue")
    updated = []
    changes = []
    now = timezone.now()
    for origin in origins:
        target_date = target_date_for(anchor, origin.offset_days, zone)
        if origin.issue.target_date == target_date:
            continue
        changes.append((str(origin.issue.id), origin.issue.target_date, target_date))
        origin.issue.target_date = target_date
        origin.issue.updated_at = now
        updated.append(origin.issue)
    if updated:
        Issue.objects.bulk_update(updated, ["target_date", "updated_at"])
    if changes and actor is not None:
        from plane.bgtasks.issue_activities_task import issue_activity

        epoch = int(now.timestamp())
        origin_host = base_host(request=request, is_app=True) if request is not None else None
        actor_id = str(actor.id)
        project_id = str(issue.project_id)
        transaction.on_commit(
            lambda: [
                issue_activity.delay(
                    type="issue.activity.updated",
                    requested_data=json.dumps({"target_date": str(new)}),
                    current_instance=json.dumps({"target_date": str(old) if old else None}),
                    issue_id=child_id,
                    actor_id=actor_id,
                    project_id=project_id,
                    epoch=epoch,
                    notification=True,
                    origin=origin_host,
                )
                for child_id, old, new in changes
            ]
        )
    return len(updated)
