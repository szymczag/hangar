# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Who may write, read and withdraw a workspace's invitations.

``WorkSpaceAdminPermission`` admits members as well as admins, despite its
name, and the invitation endpoints used it. A plain member could therefore
invite, change the role of any pending invitation, and withdraw one an admin
had sent. Inviting is an admin's act here unless the operator turns on
``ALLOW_MEMBERS_TO_INVITE``; then a member may invite (at most at their own
role, which the view checks) and see and manage the invitations they sent, and
nobody else's. Guests never.
"""

# Third party imports
from rest_framework.permissions import BasePermission

# Module imports
from plane.db.models import WorkspaceMember
from plane.utils.invite_policy import members_can_invite

ADMIN = 20
MEMBER = 15


def _role_in(user, slug):
    return (
        WorkspaceMember.objects.filter(member=user, workspace__slug=slug, is_active=True)
        .values_list("role", flat=True)
        .first()
    )


def _workspace_role(request, view):
    if request.user.is_anonymous:
        return None
    return _role_in(request.user, view.workspace_slug)


def _role_can_invite(role):
    return role == ADMIN or (role == MEMBER and members_can_invite())


def can_invite_to_workspace(user, slug):
    """Whether ``user`` may invite somebody new to the workspace: an admin, or a member where members may."""
    if user is None or user.is_anonymous or not user.is_active:
        return False
    return _role_can_invite(_role_in(user, slug))


class WorkspaceInvitePermission(BasePermission):
    message = "Only workspace admins can manage invitations on this instance."

    def has_permission(self, request, view):
        return _role_can_invite(_workspace_role(request, view))

    def has_object_permission(self, request, view, obj):
        role = _workspace_role(request, view)
        if role == ADMIN:
            return True
        if role != MEMBER or not members_can_invite():
            return False
        # The view's queryset already hides other people's invitations from a
        # member (404); this is the same rule again, for every method.
        return obj.created_by_id is not None and obj.created_by_id == request.user.id
