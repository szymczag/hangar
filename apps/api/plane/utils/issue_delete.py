# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import transaction
from django.utils import timezone

from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import Issue, IssueActivity, ProjectMember, WorkspaceMember

ADMIN_ROLE = 20


def detach_sub_issues_not_created_by(issue_id, user_id):
    """Detach the sub-work items under ``issue_id`` that ``user_id`` did not create.

    Deleting a work item soft-deletes its whole sub-work-item tree. Members can re-parent any work
    item, so a creator who is not a project admin could otherwise delete other people's work items by
    nesting them under their own. A detached item keeps its own sub-work items. Each detached item
    gets a parent-change activity entry, attributed to ``user_id``, and a new ``updated_at``.
    """
    seen = {issue_id}
    frontier = [issue_id]
    now = timezone.now()
    epoch = int(now.timestamp())
    while frontier:
        children = Issue.objects.filter(parent_id__in=frontier)
        detached = list(
            children.exclude(created_by_id=user_id)
            .select_related("parent__project")
            .only(
                "id",
                "project_id",
                "workspace_id",
                "parent__id",
                "parent__sequence_id",
                "parent__project__identifier",
            )
        )
        if detached:
            Issue.objects.filter(id__in=[child.id for child in detached]).update(
                parent=None, updated_at=now, updated_by_id=user_id
            )
            IssueActivity.objects.bulk_create(
                [
                    IssueActivity(
                        issue_id=child.id,
                        actor_id=user_id,
                        verb="updated",
                        old_value=f"{child.parent.project.identifier}-{child.parent.sequence_id}",
                        new_value="",
                        field="parent",
                        project_id=child.project_id,
                        workspace_id=child.workspace_id,
                        comment="updated the parent issue to",
                        old_identifier=child.parent.id,
                        new_identifier=None,
                        epoch=epoch,
                    )
                    for child in detached
                ]
            )
        frontier = [i for i in children.values_list("id", flat=True) if i not in seen]
        seen.update(frontier)


def delete_work_item(issue, user_id, *, keep_others_sub_issues):
    """Soft-delete ``issue``; with ``keep_others_sub_issues``, detach other people's sub-work items first.

    The detach and the delete commit together, so a failed delete leaves every sub-work item attached.
    The cascade to related rows (sub-work items included) is queued on commit of the outermost
    transaction, so it only ever reads the committed, detached state, even when a caller wraps this
    in its own transaction.
    """
    with transaction.atomic():
        if keep_others_sub_issues:
            detach_sub_issues_not_created_by(issue.id, user_id)
        issue.deleted_at = timezone.now()
        issue.save()
        app_label, model_name, pk = issue._meta.app_label, issue._meta.model_name, issue.pk
        transaction.on_commit(lambda: soft_delete_related_objects.delay(app_label, model_name, pk))


def is_project_or_workspace_admin(slug, project_id, user_id):
    """Whether the user is an active admin of the project or of its workspace."""
    return (
        ProjectMember.objects.filter(
            workspace__slug=slug, project_id=project_id, member_id=user_id, is_active=True, role=ADMIN_ROLE
        ).exists()
        or WorkspaceMember.objects.filter(
            workspace__slug=slug, member_id=user_id, is_active=True, role=ADMIN_ROLE
        ).exists()
    )
