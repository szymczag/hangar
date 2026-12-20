# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The shape of an invitation request: ``emails`` is a list of ``{"email", "role"}``."""

# plane.app.permissions.base.ROLE: guest, member, admin.
GUEST = 5
INVITE_ROLES = frozenset({5, 15, 20})


def _role(entry):
    role = entry.get("role", GUEST)
    if isinstance(role, bool):
        return None
    if isinstance(role, str) and role.isascii() and role.isdecimal():
        role = int(role)
    if not isinstance(role, int) or role not in INVITE_ROLES:
        return None
    return role


def normalized_invite_entries(emails):
    """The entries with an integer role, or None when the payload is malformed.

    Each entry must be an object with a string ``email`` and, optionally, a role
    that is one of the workspace roles (as an integer or its ASCII digits).
    """
    if not isinstance(emails, list):
        return None
    entries = []
    for entry in emails:
        if not isinstance(entry, dict) or not isinstance(entry.get("email"), str):
            return None
        role = _role(entry)
        if role is None:
            return None
        entries.append({**entry, "role": role})
    return entries
