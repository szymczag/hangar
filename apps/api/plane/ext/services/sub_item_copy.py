# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Copying the direct sub-work items of a work item onto its copy.

Runs inside the transaction that creates the copy, so the copy exists with all
its sub-work items or not at all. The items are created one at a time through
``Issue.objects.create()``, which allocates numbers and sort order (see
``workshop_checklist``); what hangs off them is read and written in bulk.
"""

import json

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from plane.db.models import (
    EstimatePoint,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueType,
    Label,
    ProjectMember,
    State,
)
from plane.ext.models import IssuePropertyValue, TrainerProfile, WorkshopChecklistOrigin
from plane.ext.services.work_items import (
    WorkItemInvariantError,
    project_default_issue_type,
    validate_work_item_assignment,
)
from plane.ext.services.workshop_checklist import ASSIGNABLE_ROLE, set_manual_order
from plane.utils.content_validator import validate_html_content

MAX_COPIED_SUB_ITEMS = 100
# Image files one copy may store. A work item whose images do not fit keeps
# showing the source's files.
MAX_COPIED_IMAGES = 50

FIELD = "copy_sub_items_from"


def _sources(source_id, project_id):
    """The sub-work items to copy, oldest first: the ones the source lists and counts."""
    if not Issue.objects.filter(pk=source_id, project_id=project_id).exists():
        raise WorkItemInvariantError(FIELD, "The work item to copy sub-work items from was not found.")
    sources = list(
        Issue.issue_objects.filter(parent_id=source_id, project_id=project_id)
        .select_related("type", "checklist_origin")
        .order_by("created_at", "sequence_id")[: MAX_COPIED_SUB_ITEMS + 1]
    )
    if len(sources) > MAX_COPIED_SUB_ITEMS:
        raise WorkItemInvariantError(FIELD, f"A copy can include at most {MAX_COPIED_SUB_ITEMS} sub-work items.")
    return sources


def _ids_by_issue(rows):
    grouped = {}
    for issue_id, value in rows:
        grouped.setdefault(issue_id, []).append(value)
    return grouped


def _is_workshop(issue_type):
    return issue_type is not None and issue_type.system_key == IssueType.SystemKey.WORKSHOP


def _sanitized(html):
    """The description as creating the work item by hand would store it."""
    is_valid, _, clean = validate_html_content(html)
    if not is_valid:
        raise WorkItemInvariantError(FIELD, "The description of a sub-work item is not valid.")
    return clean or "<p></p>"


def copy_sub_items(*, source_id, parent, actor):
    """Create copies of the source's direct sub-work items under ``parent``.

    Call inside the transaction that creates ``parent``. State is the project's
    default and dates are empty: the copy is new work. Returns the created items
    and the number of assignments left out because the person can no longer hold
    work in the project.
    """
    project_id, workspace_id = parent.project_id, parent.workspace_id
    sources = _sources(source_id, project_id)
    if not sources:
        return {"created": [], "assignee_ids": {}, "skipped_assignees": 0}

    source_ids = [source.id for source in sources]
    assignees = _ids_by_issue(
        IssueAssignee.objects.filter(issue_id__in=source_ids)
        .order_by("created_at", "id")
        .values_list("issue_id", "assignee_id")
    )
    labels = _ids_by_issue(
        IssueLabel.objects.filter(
            issue_id__in=source_ids, label__in=Label.objects.filter(project_id=project_id)
        ).values_list("issue_id", "label_id")
    )
    members = dict(ProjectMember.objects.filter(project_id=project_id, is_active=True).values_list("member_id", "role"))
    trainers = set(
        TrainerProfile.objects.filter(workspace_id=workspace_id, status=TrainerProfile.Status.ACTIVE).values_list(
            "user_id", flat=True
        )
    )
    types = {
        issue_type.id: issue_type
        for issue_type in IssueType.objects.filter(
            project_issue_types__project_id=project_id, is_active=True, is_epic=False
        )
    }
    # For an item whose own type the copy cannot have.
    fallback_type = project_default_issue_type(project_id)
    points = set(EstimatePoint.objects.filter(project_id=project_id).values_list("id", flat=True))
    state = State.objects.filter(project_id=project_id, default=True).first()
    # One parent and types already limited to this project's active ones: asked once.
    validate_work_item_assignment(
        project_id=project_id, workspace_id=workspace_id, issue_type=fallback_type, parent=parent
    )

    copies, kept_assignees, skipped = {}, {}, 0
    for source in sources:
        wanted = dict.fromkeys(assignees.get(source.id, ()))
        kept = [user_id for user_id in wanted if members.get(user_id, 0) >= ASSIGNABLE_ROLE]
        skipped += len(wanted) - len(kept)
        issue_type = types.get(source.type_id, fallback_type)
        # A Workshop needs assignees who are all active trainers (validate_workshop_rules).
        # It gets no default checklist: the copy has exactly the items it announced.
        if _is_workshop(issue_type) and (not kept or set(kept) - trainers):
            issue_type = fallback_type
        copies[source.id] = child = Issue.objects.create(
            name=source.name,
            description_html=_sanitized(source.description_html),
            priority=source.priority,
            estimate_point_id=source.estimate_point_id if source.estimate_point_id in points else None,
            type=issue_type,
            state=state,
            parent=parent,
            project=parent.project,
            workspace_id=workspace_id,
            created_by=actor,
            updated_by=actor,
        )
        kept_assignees[child.id] = kept
    # Under "Manual" too the copies stand as their sources do.
    set_manual_order([copies[source.id] for source in sorted(sources, key=lambda source: source.sort_order)])

    scope = {
        "project_id": project_id,
        "workspace_id": workspace_id,
        "created_by_id": actor.id,
        "updated_by_id": actor.id,
    }
    IssueAssignee.objects.bulk_create(
        IssueAssignee(issue_id=issue_id, assignee_id=user_id, **scope)
        for issue_id, user_ids in kept_assignees.items()
        for user_id in user_ids
    )
    IssueLabel.objects.bulk_create(
        IssueLabel(issue_id=copies[source_id].id, label_id=label_id, **scope)
        for source_id, label_ids in labels.items()
        for label_id in dict.fromkeys(label_ids)
    )
    _copy_property_values(copies, members, scope)
    if _is_workshop(parent.type):
        # Their due dates are filled in when the new Workshop is scheduled.
        WorkshopChecklistOrigin.objects.bulk_create(
            WorkshopChecklistOrigin(
                issue_id=copies[source.id].id,
                workspace_id=workspace_id,
                item_id=source.checklist_origin.item_id,
                offset_days=source.checklist_origin.offset_days,
                due_date_source=WorkshopChecklistOrigin.DueDateSource.SYSTEM,
                created_by_id=actor.id,
                updated_by_id=actor.id,
            )
            for source in sources
            if hasattr(source, "checklist_origin")
        )

    return {"created": list(copies.values()), "assignee_ids": kept_assignees, "skipped_assignees": skipped}


def _copy_property_values(copies, members, scope):
    """The values a copy can hold: of its own type's active properties, naming current members."""
    rows = (
        IssuePropertyValue.objects.filter(issue_id__in=list(copies), property__is_active=True)
        .filter(Q(value_option__isnull=True) | Q(value_option__deleted_at__isnull=True))
        .filter(property__deleted_at__isnull=True)
        .select_related("property")
        .order_by("created_at", "id")
    )
    IssuePropertyValue.objects.bulk_create(
        IssuePropertyValue(
            issue_id=copies[value.issue_id].id,
            property_id=value.property_id,
            value_text=value.value_text,
            value_number=value.value_number,
            value_boolean=value.value_boolean,
            value_date=value.value_date,
            value_option_id=value.value_option_id,
            value_member_id=value.value_member_id,
            **scope,
        )
        for value in rows
        if value.property.issue_type_id == copies[value.issue_id].type_id
        and (value.value_member_id is None or value.value_member_id in members)
    )


def queue_created_sub_items(*, parent, result, actor, slug, origin, notification=True):
    """Queue for every created sub-work item what creating it by hand queues.

    Call after the commit. ``assignee_ids`` is what records and subscribes the
    assignees, and with ``notification`` notifies them. The description stays out
    of the payload, so its old mentions notify nobody again.
    """
    # Imported here: these tasks import the serializers, which import this module.
    from plane.bgtasks.issue_activities_task import issue_activity
    from plane.bgtasks.issue_description_version_task import issue_description_version_task
    from plane.bgtasks.webhook_task import model_activity

    epoch = int(timezone.now().timestamp())
    actor_id, project_id = str(actor.id), str(parent.project_id)
    for child in result["created"]:
        payload = {"name": child.name, "parent_id": str(parent.id)}
        if result["assignee_ids"][child.id]:
            payload["assignee_ids"] = [str(user_id) for user_id in result["assignee_ids"][child.id]]
        issue_activity.delay(
            type="issue.activity.created",
            requested_data=json.dumps(payload),
            actor_id=actor_id,
            issue_id=str(child.id),
            project_id=project_id,
            current_instance=None,
            epoch=epoch,
            notification=notification,
            origin=origin,
        )
        model_activity.delay(
            model_name="issue",
            model_id=str(child.id),
            requested_data=payload,
            current_instance=None,
            actor_id=actor_id,
            slug=slug,
            origin=origin,
        )
        issue_description_version_task.delay(
            updated_issue=json.dumps(payload), issue_id=str(child.id), user_id=actor_id, is_creating=True
        )


def announce_sub_items(*, parent, result, actor, slug, origin):
    """After the commit, queue what creating every copy by hand queues, and its images."""
    # Imported here: this task imports the serializers, which import this module.
    from plane.bgtasks.copy_s3_object import copy_s3_objects_of_description_and_assets, extract_asset_ids

    if not result["created"]:
        return

    def queue():
        queue_created_sub_items(parent=parent, result=result, actor=actor, slug=slug, origin=origin)
        # The copies embed the source's image files, which are deleted with the
        # source. Each gets its own; the parent's description was copied too.
        left = MAX_COPIED_IMAGES
        for issue in [parent, *result["created"]]:
            images = len(set(extract_asset_ids(issue.description_html or "", "image-component")))
            if not images or images > left:
                continue
            left -= images
            copy_s3_objects_of_description_and_assets.delay(
                entity_name="ISSUE",
                entity_identifier=str(issue.id),
                project_id=str(parent.project_id),
                slug=slug,
                user_id=str(actor.id),
                max_copies=images,
            )

    transaction.on_commit(queue)
