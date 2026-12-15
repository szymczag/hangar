# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Who may see other users' email addresses in v1 API responses.

Email addresses are returned only to active workspace members with a role
above guest in the workspace named by the URL, as in the web app's workspace
member list. A caller always sees their own address.

The v1 base views open a scope for each request; serializers that render a
user consult it, so the rule holds wherever a user object appears, including
every ``expand=`` path. Outside a v1 request there is no scope and the
serializers render as before.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from plane.db.models import WorkspaceMember
from plane.utils.permissions import ROLE


def caller_sees_member_emails(user, slug):
    """True if ``user`` is an active member above guest of workspace ``slug``."""
    if not slug or not getattr(user, "is_authenticated", False):
        return False
    return WorkspaceMember.objects.filter(
        workspace__slug=slug, member=user, is_active=True, role__gt=ROLE.GUEST.value
    ).exists()


class _EmailScope:
    def __init__(self, view, slug):
        # The view's request is replaced by the authenticated DRF request
        # after the scope opens, so the caller is read when first needed.
        self._view = view
        self._slug = slug
        self._allowed = None

    def allows(self, user_id):
        user = self._view.request.user
        if user_id is not None and getattr(user, "is_authenticated", False) and str(user_id) == str(user.id):
            return True
        if self._allowed is None:
            self._allowed = caller_sees_member_emails(user, self._slug)
        return self._allowed


_scope = ContextVar("v1_member_email_scope", default=None)


@contextmanager
def member_email_scope(view, slug):
    token = _scope.set(_EmailScope(view, slug))
    try:
        yield
    finally:
        _scope.reset(token)


def email_visible(user_id):
    """Whether the current v1 caller may see the email of user ``user_id``."""
    scope = _scope.get()
    return scope is None or scope.allows(user_id)
