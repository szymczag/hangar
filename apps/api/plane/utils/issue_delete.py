# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from plane.db.models import Issue, ProjectMember, WorkspaceMember

ADMIN_ROLE = 20


def detach_sub_issues_not_created_by(issue_id, user_id):
    """Detach the sub-work items under ``issue_id`` that ``user_id`` did not create.

    Deleting a work item soft-deletes its whole sub-work-item tree. Members can re-parent any work
    item, so a creator who is not a project admin could otherwise delete other people's work items by
    nesting them under their own. A detached item keeps its own sub-work items.
    """
    seen = {issue_id}
    frontier = [issue_id]
    while frontier:
        children = Issue.objects.filter(parent_id__in=frontier)
        children.exclude(created_by_id=user_id).update(parent=None)
        frontier = [i for i in children.values_list("id", flat=True) if i not in seen]
        seen.update(frontier)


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
