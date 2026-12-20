# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The restricted-guest rule for work items, defined once.

A restricted guest is a user whose project membership is active, not deleted,
has the GUEST role, and belongs to a project with ``guest_view_all_features``
off. A restricted guest sees only the work items they created. Admins, members
and guests of a project with ``guest_view_all_features`` on see every work item
of the project.

Every check of this rule goes through this module: the queryset filters
(``visible_issues_q``, ``guest_visible_issues_q``, ``visible_relation_prefetches``)
and the per-object checks
(``is_restricted_guest``, ``restricted_guest_hides``, ``guest_cannot_view_issue``,
``issue_hidden_from_user``, ``is_restricted_membership``).
``plane/tests/unit/utils/test_guest_visibility_guard.py`` fails when the rule is
written out anywhere else.
"""

from django.db.models import Q

from plane.db.models.project import ROLE, ProjectMember


def is_restricted_membership(role, guest_view_all_features):
    """The rule for one membership row the caller already holds: role and the
    project's ``guest_view_all_features``."""
    return role == ROLE.GUEST.value and not guest_view_all_features


def restricted_guest_memberships(user_id, **scope):
    """The user's memberships that limit them to the work items they created.
    ``scope`` narrows them, for example ``project_id=...`` and
    ``workspace__slug=...``."""
    return ProjectMember.objects.filter(
        member_id=user_id,
        role=ROLE.GUEST.value,
        is_active=True,
        project__guest_view_all_features=False,
        **scope,
    )


def restricted_guest_project_ids(user_id):
    """The projects where the user is a restricted guest, as a subquery."""
    return restricted_guest_memberships(user_id).values("project_id")


def is_restricted_guest(user_id, project_id, **workspace_scope):
    """Whether the user is a restricted guest of the project. ``workspace_scope``
    pins the workspace, for example ``workspace__slug=slug`` or
    ``workspace_id=...``."""
    return restricted_guest_memberships(user_id, project_id=project_id, **workspace_scope).exists()


def restricted_guest_hides(user_id, project_id, created_by_id, **workspace_scope):
    """Whether the rule hides an object of the project created by
    ``created_by_id`` from the user."""
    return created_by_id != user_id and is_restricted_guest(user_id, project_id, **workspace_scope)


def guest_cannot_view_issue(user_id, issue, **workspace_scope):
    """True when ``issue`` exists and the rule hides it from the user. A missing
    issue (None) returns False: the caller answers it as missing."""
    if issue is None:
        return False
    return restricted_guest_hides(user_id, issue.project_id, issue.created_by_id, **workspace_scope)


def issue_hidden_from_user(*, user_id, project_id, issue_id, workspace_scope):
    """Whether the rule hides the work item ``issue_id`` from the user.

    For a restricted guest, a work item that does not exist in the project (or
    is soft-deleted) counts as hidden. Ownership is checked with
    ``Issue.objects``, so the guest's own archived, draft and triage work items
    stay visible. ``workspace_scope`` is a lookup dict that pins the workspace,
    for example ``{"workspace__slug": slug}`` or ``{"workspace_id": workspace_id}``.
    """
    from plane.db.models import Issue

    if not is_restricted_guest(user_id, project_id, **workspace_scope):
        return False
    owns_issue = Issue.objects.filter(
        **workspace_scope,
        pk=issue_id,
        project_id=project_id,
        created_by_id=user_id,
    ).exists()
    return not owns_issue


def guest_visible_issues_q(user_id):
    """Issues ``user_id`` may see under the rule, as a Q.

    In a project where the user is a restricted guest only the issues they
    created match; in every other project there is no limit. It does not check
    membership: use it on issues the caller reached through one they may see,
    such as the children ``sub_issues_count`` counts, together with
    ``project_id=OuterRef(...)`` so only children in the parent's own project
    count. The restricted projects are one uncorrelated subquery, so inside a
    per-row subquery it adds no query per row.
    """
    return Q(created_by_id=user_id) | ~Q(project_id__in=restricted_guest_project_ids(user_id))


def visible_issues_q(user, prefix=""):
    """Issues (reached through ``prefix``) in projects where ``user`` (a user or
    a user id) holds an active, not deleted membership, limited by the rule.

    Use it within a single ``filter()`` call so every condition shares one
    project-member join.
    """
    member = f"{prefix}project__project_projectmember__"
    return Q(**{f"{member}member": user, f"{member}is_active": True, f"{member}deleted_at__isnull": True}) & (
        Q(**{f"{member}role__gt": ROLE.GUEST.value})
        | Q(**{f"{prefix}project__guest_view_all_features": True})
        | Q(**{f"{prefix}created_by": user})
    )


def visible_relation_prefetches(user, expand=("issue_relation", "issue_related")):
    """Prefetches for the ``issue_relation`` and ``issue_related`` names in
    ``expand`` that keep only relations whose other work item ``user`` (a user
    or a user id) may view under ``visible_issues_q``. Relations can cross
    projects, so the other side is checked on its own."""
    from django.db.models import Prefetch

    from plane.db.models import Issue, IssueRelation

    visible_ids = Issue.objects.filter(visible_issues_q(user)).values("id")
    querysets = {
        "issue_relation": IssueRelation.objects.filter(related_issue_id__in=visible_ids).select_related(
            "related_issue__project", "related_issue__state"
        ),
        "issue_related": IssueRelation.objects.filter(issue_id__in=visible_ids).select_related(
            "issue__project", "issue__state"
        ),
    }
    return [Prefetch(name, queryset=queryset) for name, queryset in querysets.items() if name in (expand or ())]
