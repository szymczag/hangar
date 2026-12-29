# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db.models import BooleanField, F, FilteredRelation, Q, UUIDField, Value, QuerySet, OuterRef, Subquery
from django.db.models.functions import Coalesce

# Module imports
from plane.db.models import (
    Cycle,
    Issue,
    Label,
    Module,
    Project,
    ProjectMember,
    State,
    WorkspaceMember,
    IssueAssignee,
    ModuleIssue,
    IssueLabel,
)
from typing import Optional, Dict, Any, Union, List

# Fork (see FORK.md): grouping by the nearest Epic ancestor.
from plane.ext.services.work_items import EpicAncestor

EPIC_GROUP_FIELD = "epic_id"

# Fork (see FORK.md row 339): group field -> the relation it reads and that relation's column.
RELATION_GROUP_FIELDS = {
    "labels__id": ("label_issue", "label_id"),
    "assignees__id": ("issue_assignee", "assignee_id"),
    "issue_module__module_id": ("issue_module", "module_id"),
}


def annotate_relation_groups(queryset: QuerySet[Issue], *group_fields: Optional[str]) -> QuerySet[Issue]:
    """Give each work item one row per label, assignee or module it has now, and one with NULL if it has none.

    Removed relations keep their row with deleted_at set. They are left out in the join: a
    filter after it would drop a work item that has only such rows. The annotation takes the
    name of the group field, so the paginators read it instead of joining the relation again.
    """
    for group_field in group_fields:
        if group_field in RELATION_GROUP_FIELDS:
            relation, column = RELATION_GROUP_FIELDS[group_field]
            current = FilteredRelation(relation, condition=Q(**{f"{relation}__deleted_at__isnull": True}))
            queryset = queryset.annotate(**{f"current_{relation}": current}).annotate(
                **{group_field: F(f"current_{relation}__{column}")}
            )
    return queryset


def issue_queryset_grouper(
    queryset: QuerySet[Issue],
    group_by: Optional[str],
    sub_group_by: Optional[str],
) -> QuerySet[Issue]:
    FIELD_MAPPER: Dict[str, str] = {
        "label_ids": "labels__id",
        "assignee_ids": "assignees__id",
        "module_ids": "issue_module__module_id",
    }

    queryset = annotate_relation_groups(queryset, group_by, sub_group_by)

    # The ancestry walk runs per row, so it is only annotated when requested.
    if EPIC_GROUP_FIELD in {group_by, sub_group_by}:
        queryset = queryset.annotate(epic_id=EpicAncestor())

    issue_assignee_subquery = Subquery(
        IssueAssignee.objects.filter(
            issue_id=OuterRef("pk"),
            deleted_at__isnull=True,
        )
        .values("issue_id")
        .annotate(arr=ArrayAgg("assignee_id", order_by="assignee_id", distinct=True))
        .values("arr")
    )

    issue_module_subquery = Subquery(
        ModuleIssue.objects.filter(
            issue_id=OuterRef("pk"),
            deleted_at__isnull=True,
            module__archived_at__isnull=True,
        )
        .values("issue_id")
        .annotate(arr=ArrayAgg("module_id", order_by="module_id", distinct=True))
        .values("arr")
    )

    issue_label_subquery = Subquery(
        IssueLabel.objects.filter(issue_id=OuterRef("pk"), deleted_at__isnull=True)
        .values("issue_id")
        .annotate(arr=ArrayAgg("label_id", order_by="label_id", distinct=True))
        .values("arr")
    )

    annotations_map: Dict[str, Any] = {
        "assignee_ids": Coalesce(issue_assignee_subquery, Value([], output_field=ArrayField(UUIDField()))),
        "label_ids": Coalesce(issue_label_subquery, Value([], output_field=ArrayField(UUIDField()))),
        "module_ids": Coalesce(issue_module_subquery, Value([], output_field=ArrayField(UUIDField()))),
        "is_epic": Coalesce(F("type__is_epic"), Value(False), output_field=BooleanField()),
    }

    default_annotations: Dict[str, Any] = {}

    for key, expression in annotations_map.items():
        mapped_field = FIELD_MAPPER.get(key)
        if mapped_field is not None and mapped_field in {group_by, sub_group_by}:
            continue
        default_annotations[key] = expression

    return queryset.annotate(**default_annotations)


def issue_on_results(
    issues: QuerySet[Issue],
    group_by: Optional[str],
    sub_group_by: Optional[str],
) -> List[Dict[str, Any]]:
    FIELD_MAPPER: Dict[str, str] = {
        "labels__id": "label_ids",
        "assignees__id": "assignee_ids",
        "issue_module__module_id": "module_ids",
    }

    original_list: List[str] = ["assignee_ids", "label_ids", "module_ids"]

    required_fields: List[str] = [
        "id",
        "name",
        "state_id",
        "sort_order",
        "completed_at",
        "estimate_point",
        "priority",
        "start_date",
        "target_date",
        "sequence_id",
        "project_id",
        "parent_id",
        "type_id",
        "is_epic",
        "cycle_id",
        "sub_issues_count",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "attachment_count",
        "link_count",
        "is_draft",
        "archived_at",
        "state__group",
    ]

    if group_by in FIELD_MAPPER:
        original_list.remove(FIELD_MAPPER[group_by])
        original_list.append(group_by)

    if sub_group_by in FIELD_MAPPER:
        original_list.remove(FIELD_MAPPER[sub_group_by])
        original_list.append(sub_group_by)

    if EPIC_GROUP_FIELD in {group_by, sub_group_by}:
        required_fields.append(EPIC_GROUP_FIELD)

    required_fields.extend(original_list)
    return list(issues.values(*required_fields))


def issue_group_values(
    field: str,
    slug: str,
    project_id: Optional[str] = None,
    filters: Dict[str, Any] = {},
    queryset: Optional[QuerySet] = None,
    user: Optional[Any] = None,
) -> List[Union[str, Any]]:
    if not project_id and user is None:
        raise ValueError("issue_group_values needs a project_id or a user")

    # Project-scoped keys come from the given project, workspace-wide ones from the user's projects
    project_ids = (
        [project_id]
        if project_id
        else ProjectMember.objects.filter(workspace__slug=slug, member=user, is_active=True).values("project_id")
    )

    if field == "state_id":
        queryset = State.objects.filter(is_triage=False, workspace__slug=slug, project_id__in=project_ids)
        return list(queryset.values_list("id", flat=True))

    if field == "labels__id":
        queryset = Label.objects.filter(workspace__slug=slug, project_id__in=project_ids).values_list("id", flat=True)
        return list(queryset) + ["None"]

    if field == "assignees__id":
        if project_id:
            members = ProjectMember.objects.filter(workspace__slug=slug, project_id=project_id, is_active=True)
        else:
            members = WorkspaceMember.objects.filter(workspace__slug=slug, is_active=True)
        # Fork (see FORK.md row 339): with sub-groups, only the groups named here are listed.
        return [*members.values_list("member_id", flat=True), "None"]

    if field == "issue_module__module_id":
        queryset = Module.objects.filter(workspace__slug=slug, project_id__in=project_ids).values_list("id", flat=True)
        return list(queryset) + ["None"]

    if field == "cycle_id":
        queryset = Cycle.objects.filter(workspace__slug=slug, project_id__in=project_ids).values_list("id", flat=True)
        return list(queryset) + ["None"]

    if field == "project_id":
        return list(Project.objects.filter(workspace__slug=slug, id__in=project_ids).values_list("id", flat=True))

    if field == "priority":
        return ["low", "medium", "high", "urgent", "none"]

    if field == "state__group":
        return ["backlog", "unstarted", "started", "completed", "cancelled"]

    if field == "target_date":
        queryset = queryset.values_list("target_date", flat=True).distinct()
        if project_id:
            return list(queryset.filter(project_id=project_id))
        else:
            return list(queryset)

    if field == "start_date":
        queryset = queryset.values_list("start_date", flat=True).distinct()
        if project_id:
            return list(queryset.filter(project_id=project_id))
        else:
            return list(queryset)

    if field == "created_by":
        queryset = queryset.values_list("created_by", flat=True).distinct()
        if project_id:
            return list(queryset.filter(project_id=project_id))
        else:
            return list(queryset)

    # Fork (see FORK.md): hierarchy groups are the parents and Epics that the
    # filtered work items actually reference, so no group names an item the
    # viewer cannot list.
    if field == "parent_id":
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        return [
            *queryset.filter(parent_id__isnull=False).order_by().values_list("parent_id", flat=True).distinct(),
            "None",
        ]

    if field == EPIC_GROUP_FIELD:
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        epic_ids = (
            queryset.annotate(epic_id=EpicAncestor())
            .filter(epic_id__isnull=False)
            .order_by()
            .values_list("epic_id", flat=True)
            .distinct()
        )
        return [*epic_ids, "None"]

    return []
