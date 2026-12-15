# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from plane.db.models import WorkspaceMember, ProjectMember
from functools import wraps
from django.db.models import Q
from rest_framework.response import Response
from rest_framework import status

from enum import Enum


class ROLE(Enum):
    ADMIN = 20
    MEMBER = 15
    GUEST = 5


def allow_permission(allowed_roles, level="PROJECT", creator=False, model=None):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(instance, request, *args, **kwargs):
            # Check for creator if required
            if creator and model:
                # check if the user is part of the workspace or not
                if not WorkspaceMember.objects.filter(
                    member=request.user,
                    workspace__slug=kwargs["slug"],
                    is_active=True,
                ).exists():
                    return Response(
                        {"error": "You don't have the required permissions."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

                # project-level creator access also requires active membership of the URL project
                if (
                    level != "WORKSPACE"
                    and not ProjectMember.objects.filter(
                        member=request.user,
                        workspace__slug=kwargs["slug"],
                        project_id=kwargs["project_id"],
                        is_active=True,
                    ).exists()
                ):
                    return Response(
                        {"error": "You don't have the required permissions."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

                obj = model.objects.filter(id=kwargs["pk"], created_by=request.user).exists()
                if obj:
                    return view_func(instance, request, *args, **kwargs)

            # Convert allowed_roles to their values if they are enum members
            allowed_role_values = [role.value if isinstance(role, ROLE) else role for role in allowed_roles]

            # Check role permissions
            if level == "WORKSPACE":
                if WorkspaceMember.objects.filter(
                    member=request.user,
                    workspace__slug=kwargs["slug"],
                    role__in=allowed_role_values,
                    is_active=True,
                ).exists():
                    return view_func(instance, request, *args, **kwargs)
            else:
                is_user_has_allowed_role = ProjectMember.objects.filter(
                    member=request.user,
                    workspace__slug=kwargs["slug"],
                    project_id=kwargs["project_id"],
                    role__in=allowed_role_values,
                    is_active=True,
                ).exists()

                # Return if the user has the allowed role else if they are workspace admin and part of the project regardless of the role # noqa: E501
                if is_user_has_allowed_role:
                    return view_func(instance, request, *args, **kwargs)
                elif (
                    ProjectMember.objects.filter(
                        member=request.user,
                        workspace__slug=kwargs["slug"],
                        project_id=kwargs["project_id"],
                        is_active=True,
                    ).exists()
                    and WorkspaceMember.objects.filter(
                        member=request.user,
                        workspace__slug=kwargs["slug"],
                        role=ROLE.ADMIN.value,
                        is_active=True,
                    ).exists()
                ):
                    return view_func(instance, request, *args, **kwargs)

            # Return permission denied if no conditions are met
            return Response(
                {"error": "You don't have the required permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return _wrapped_view

    return decorator


def guest_visible_issues_q(user_id):
    """Issues ``user_id`` may see under the restricted-guest rule, as a Q.

    In a project where the user is a restricted guest (role GUEST, active,
    ``guest_view_all_features`` off) only the issues they created match; in
    every other project there is no limit. It does not check membership: use it
    on issues the caller reached through one they may see, such as the children
    ``sub_issues_count`` counts, together with ``project_id=OuterRef(...)`` so
    only children in the parent's own project count, as in the sub-work item
    list. The restricted projects are one uncorrelated subquery, so inside a
    per-row subquery it adds no query per row.
    """
    restricted_projects = ProjectMember.objects.filter(
        member_id=user_id,
        role=ROLE.GUEST.value,
        is_active=True,
        project__guest_view_all_features=False,
    ).values("project_id")
    return Q(created_by_id=user_id) | ~Q(project_id__in=restricted_projects)


def issue_hidden_from_guest(request, slug, project_id, issue_id):
    """Return True when the caller is a *restricted* project guest who must not
    see the given issue's data or sub-resources.

    A project member with role GUEST on a project whose
    ``guest_view_all_features`` is disabled may only see issues they created,
    the same rule issue detail applies. Issue sub-resource endpoints
    (attachments, activity, comments, reactions, versions, relations) apply it
    through this helper.

    Ownership is checked with ``Issue.objects`` (like issue detail), so the
    guest's own archived, draft and triage issues stay visible.

    Returns False for admins, members, unrestricted guests, and for the guest's
    own issues. Callers should translate a True result into a 403.
    """
    return issue_hidden_from_user(
        user_id=request.user.id,
        project_id=project_id,
        issue_id=issue_id,
        workspace_scope={"workspace__slug": slug},
    )


def issue_hidden_from_user(*, user_id, project_id, issue_id, workspace_scope):
    """The rule behind ``issue_hidden_from_guest``, for callers holding a user id
    rather than a request, such as the file asset read check.

    ``workspace_scope`` is the lookup that pins the workspace, for example
    ``{"workspace__slug": slug}`` or ``{"workspace_id": workspace_id}``.
    """
    from plane.db.models import Issue

    is_restricted_guest = ProjectMember.objects.filter(
        **workspace_scope,
        project_id=project_id,
        member_id=user_id,
        role=ROLE.GUEST.value,
        is_active=True,
        project__guest_view_all_features=False,
    ).exists()
    if not is_restricted_guest:
        return False

    owns_issue = Issue.objects.filter(
        **workspace_scope,
        pk=issue_id,
        project_id=project_id,
        created_by_id=user_id,
    ).exists()
    return not owns_issue
