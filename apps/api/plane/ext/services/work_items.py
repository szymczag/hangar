# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only

from collections.abc import Mapping

from django.db import connection
from django.db.models import F, Func, UUIDField

from plane.db.models import Issue, IssueAssignee, IssueType, Project
from plane.db.models.issue_type import ProjectIssueType

MAX_HIERARCHY_DEPTH = 100

# The request keys whose rules compare the work item with others in its project:
# parent cycles, an Epic without a parent, no Workshop where Workshops are off
# and, in the public API only, one work item per external id. An edit that sends
# one of them locks the project. A new writable field with such a rule belongs here.
APP_PROJECT_LOCK_KEYS = frozenset({"parent_id", "type_id"})
PUBLIC_PROJECT_LOCK_KEYS = APP_PROJECT_LOCK_KEYS | {"parent", "type", "external_id", "external_source"}


class EpicAncestor(Func):
    """The nearest Epic in a work item's parent chain, the work item itself included.

    A correlated scalar subquery, so the ORM resolves the outer work item column
    and the expression can group, partition, and count like a model field. The
    walk follows live (not soft-deleted) rows and stops at the hierarchy depth
    cap, which also bounds it on damaged cyclic data.
    """

    template = (
        "(WITH RECURSIVE hangar_epic_ancestry(id, parent_id, type_id, depth) AS ("
        " SELECT node.id, node.parent_id, node.type_id, 1"
        " FROM issues AS node"
        " WHERE node.id = %(expressions)s AND node.deleted_at IS NULL"
        " UNION ALL"
        " SELECT parent.id, parent.parent_id, parent.type_id, hangar_epic_ancestry.depth + 1"
        " FROM issues AS parent"
        " INNER JOIN hangar_epic_ancestry ON parent.id = hangar_epic_ancestry.parent_id"
        " WHERE parent.deleted_at IS NULL AND hangar_epic_ancestry.depth < " + str(MAX_HIERARCHY_DEPTH) + ""
        ")"
        " SELECT hangar_epic_ancestry.id"
        " FROM hangar_epic_ancestry"
        " INNER JOIN issue_types ON issue_types.id = hangar_epic_ancestry.type_id"
        " WHERE issue_types.is_epic"
        " ORDER BY hangar_epic_ancestry.depth"
        " LIMIT 1)"
    )
    output_field = UUIDField()

    def __init__(self, expression=None, **extra):
        super().__init__(expression if expression is not None else F("id"), **extra)


class WorkItemInvariantError(Exception):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


def parent_ancestry_ids(*, parent_id, project_id, workspace_id):
    """Return a bounded parent chain in one parameterized database query."""

    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH RECURSIVE ancestry AS (
                SELECT
                    issue.id,
                    issue.parent_id,
                    ARRAY[issue.id] AS path,
                    FALSE AS cycle,
                    1 AS depth
                FROM issues AS issue
                WHERE issue.id = %s
                  AND issue.project_id = %s
                  AND issue.workspace_id = %s
                  AND issue.deleted_at IS NULL

                UNION ALL

                SELECT
                    parent.id,
                    parent.parent_id,
                    ancestry.path || parent.id,
                    parent.id = ANY(ancestry.path) AS cycle,
                    ancestry.depth + 1 AS depth
                FROM issues AS parent
                INNER JOIN ancestry ON parent.id = ancestry.parent_id
                WHERE parent.project_id = %s
                  AND parent.workspace_id = %s
                  AND parent.deleted_at IS NULL
                  AND NOT ancestry.cycle
                  AND ancestry.depth < %s
            )
            SELECT
                ancestry.id,
                ancestry.parent_id,
                ancestry.cycle,
                ancestry.depth,
                EXISTS (
                    SELECT 1
                    FROM issues AS next_parent
                    WHERE next_parent.id = ancestry.parent_id
                      AND next_parent.project_id = %s
                      AND next_parent.workspace_id = %s
                      AND next_parent.deleted_at IS NULL
                ) AS has_parent
            FROM ancestry
            ORDER BY ancestry.depth
            """,
            [
                parent_id,
                project_id,
                workspace_id,
                project_id,
                workspace_id,
                MAX_HIERARCHY_DEPTH,
                project_id,
                workspace_id,
            ],
        )
        rows = cursor.fetchall()

    if any(row[2] for row in rows):
        raise WorkItemInvariantError("parent_id", "The existing parent hierarchy contains a cycle")
    if rows and rows[-1][3] == MAX_HIERARCHY_DEPTH and rows[-1][4]:
        raise WorkItemInvariantError(
            "parent_id",
            f"Work item hierarchy cannot exceed {MAX_HIERARCHY_DEPTH} levels",
        )
    return {row[0] for row in rows}


def configured_default_issue_type(project_id):
    """The project's active default type if one is linked, else None. Read-only.

    None means :func:`project_default_issue_type` would provision the system
    types and return the Task type, which is never an epic.
    """
    link = (
        ProjectIssueType.objects.filter(
            project_id=project_id,
            is_default=True,
            issue_type__is_active=True,
        )
        .select_related("issue_type")
        .first()
    )
    return link.issue_type if link else None


def project_default_issue_type(project_id):
    """The project's default type, provisioning the system types if none is set."""
    default_type = configured_default_issue_type(project_id)
    if default_type is not None:
        return default_type

    from plane.ext.services.issue_types import ensure_project_system_types

    project = Project.objects.get(pk=project_id)
    task_type, _ = ensure_project_system_types(project)
    return task_type


def lock_work_item_edit(*, slug, project_id, issue_id, lock_project):
    """Lock the rows an edit of one work item relies on and return its project.

    Call it in the transaction of the edit, before the work item is read:
    `save()` writes every column, so values read before the lock would undo a
    concurrent edit. A work item that does not exist locks nothing; the caller's
    own read answers for it.

    The project row comes first, then the work item. Every writer that takes both
    keeps that order. `of=("self",)` keeps the joined workspace row out of the
    lock, and FOR NO KEY UPDATE lets rows that reference these two be inserted.
    """
    projects = Project.objects.all()
    if lock_project:
        projects = projects.select_for_update(of=("self",), no_key=True)
    project = projects.get(pk=project_id, workspace__slug=slug)
    Issue.objects.select_for_update(of=("self",), no_key=True).filter(pk=issue_id, project_id=project.pk).values_list(
        "pk", flat=True
    ).first()
    return project


def sends_any_key(data, keys):
    """Whether a request body, JSON or form, names one of `keys`, whatever the value."""
    return isinstance(data, Mapping) and any(key in data for key in keys)


def validate_work_item_assignment(*, project_id, workspace_id, issue_type, parent, issue_id=None):
    """Validate and canonicalize type/parent assignment for every API surface."""

    if issue_type is not None and (
        not issue_type.is_active
        or not ProjectIssueType.objects.filter(
            project_id=project_id,
            issue_type=issue_type,
        ).exists()
    ):
        raise WorkItemInvariantError("type_id", "Work item type is not active for this project")

    scoped_parent = None
    if parent is not None:
        scoped_parent = (
            Issue.objects.filter(
                pk=parent.pk,
                workspace_id=workspace_id,
                project_id=project_id,
            )
            .only("id", "parent_id")
            .first()
        )
        if scoped_parent is None:
            raise WorkItemInvariantError("parent_id", "Parent must belong to this project")

    if issue_type is not None and issue_type.is_epic and scoped_parent is not None:
        raise WorkItemInvariantError("parent_id", "Epic work items cannot have a parent")

    if scoped_parent is None:
        return scoped_parent

    ancestry_ids = parent_ancestry_ids(
        parent_id=scoped_parent.id,
        project_id=project_id,
        workspace_id=workspace_id,
    )
    if issue_id is not None and issue_id in ancestry_ids:
        raise WorkItemInvariantError("parent_id", "Parent assignment would create a cycle")
    return scoped_parent


def _is_workshop(issue_type):
    return issue_type is not None and issue_type.system_key == IssueType.SystemKey.WORKSHOP


def validate_workshop_rules(*, instance, issue_type, assignee_ids, workspace_id, in_triage=False):
    """The Workshop invariants, for every route that creates or edits a work item.

    `instance` is the work item being edited, or None for a new one;
    `issue_type` is the type it will have; `assignee_ids` the assignees it will
    have, or None when the request leaves them alone.

    - A scheduled work item keeps the Workshop type: its sessions would be left
      describing something that is no longer a Workshop.
    - A Workshop has at least one assignee, and every assignee is an active
      trainer of the workspace.

    The assignee rule is checked when the work item becomes a Workshop or its
    assignees change, not on every edit. A trainer who is later deactivated
    leaves the Workshop non-compliant, and renaming it or moving its state must
    still work; the next change of assignees has to settle it.

    An item still in intake triage (`in_triage`) is not held to the assignee
    rule: whoever submits it, often a guest, cannot be expected to pick a
    trainer. The rule applies when the item is accepted
    (`validate_workshop_acceptance`).
    """
    from plane.ext.models import TrainerProfile, WorkshopSchedule

    type_changes = instance is None or getattr(issue_type, "pk", None) != instance.type_id
    if (
        instance is not None
        and type_changes
        and not _is_workshop(issue_type)
        and WorkshopSchedule.objects.filter(issue=instance).exists()
    ):
        raise WorkItemInvariantError("type_id", "Remove the workshop schedule before changing its type.")

    if in_triage or not _is_workshop(issue_type) or (not type_changes and assignee_ids is None):
        return
    if assignee_ids is None and instance is None:
        assignee_ids = ()
    elif assignee_ids is None:
        assignee_ids = IssueAssignee.objects.filter(issue_id=instance.pk).values_list("assignee_id", flat=True)
    assignee_ids = set(assignee_ids)
    if not assignee_ids:
        raise WorkItemInvariantError("assignees", "A Workshop requires at least one trainer.")
    active_trainers = set(
        TrainerProfile.objects.filter(
            workspace_id=workspace_id,
            user_id__in=assignee_ids,
            status=TrainerProfile.Status.ACTIVE,
        ).values_list("user_id", flat=True)
    )
    if assignee_ids - active_trainers:
        raise WorkItemInvariantError("assignees", "Workshop assignees must be active trainers.")


def validate_workshop_acceptance(issue):
    """Accepting an intake item that is a Workshop: the assignee rule applies now."""
    if not _is_workshop(issue.type):
        return
    validate_workshop_rules(
        instance=issue,
        issue_type=issue.type,
        assignee_ids=list(IssueAssignee.objects.filter(issue_id=issue.pk).values_list("assignee_id", flat=True)),
        workspace_id=issue.workspace_id,
    )
