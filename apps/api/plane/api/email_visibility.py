# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Who may see email addresses rendered by the v1 API serializers.

An email address is returned only to an active workspace member with a role
above guest in the workspace named by the URL. A caller always sees their own
address.

The v1 base views open a request scope for each request. Every v1 serializer
consults it for each field whose name contains ``email`` (see
``BaseSerializer.to_representation``), so the rule holds wherever a person's
address appears, including every ``expand=`` path.

Rendering is closed by default. With no scope open, only the current user's own
address is shown, and with no current user none is. Code that legitimately
renders every address, such as webhook payloads that only workspace admins can
configure, opens ``trusted_email_scope()`` explicitly.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from crum import get_current_user

from plane.db.models import WorkspaceMember
from plane.utils.permissions import ROLE


def caller_sees_member_emails(user, slug):
    """True if ``user`` is an active member above guest of workspace ``slug``."""
    if not slug or not getattr(user, "is_authenticated", False):
        return False
    return WorkspaceMember.objects.filter(
        workspace__slug=slug, member=user, is_active=True, role__gt=ROLE.GUEST.value
    ).exists()


def _is_own(user, owner_id, address):
    if not getattr(user, "is_authenticated", False):
        return False
    if owner_id is not None:
        return str(owner_id) == str(user.id)
    # Only a string can be an address; any other value (a flag, a count) is
    # never the caller's own, so it shows only where every address would.
    if not isinstance(address, str) or not isinstance(user.email, str):
        return False
    return bool(address.strip()) and address.strip().lower() == user.email.strip().lower()


class _RequestScope:
    def __init__(self, view, slug):
        # The view's request is replaced by the authenticated DRF request
        # after the scope opens, so the caller is read when first needed.
        self._view = view
        self._slug = slug
        self._allowed = None

    def allows(self, owner_id, address):
        user = self._view.request.user
        if _is_own(user, owner_id, address):
            return True
        if self._allowed is None:
            self._allowed = caller_sees_member_emails(user, self._slug)
        return self._allowed


class _TrustedScope:
    def allows(self, owner_id, address):
        return True


_scope = ContextVar("v1_email_scope", default=None)


@contextmanager
def _open(scope):
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)


def member_email_scope(view, slug):
    """Scope of one v1 request: the caller and the URL's workspace decide."""
    return _open(_RequestScope(view, slug))


def trusted_email_scope():
    """Render every address. Open only where full rendering is legitimate."""
    return _open(_TrustedScope())


def email_visible(owner_id=None, address=None):
    """Whether an address may be rendered.

    ``owner_id`` is the user the address belongs to, when known; otherwise the
    address itself is compared with the caller's own.
    """
    scope = _scope.get()
    if scope is not None:
        return scope.allows(owner_id, address)
    return _is_own(get_current_user(), owner_id, address)
