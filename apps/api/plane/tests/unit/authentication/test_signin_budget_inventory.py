# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every anonymous route that checks a password or a magic code spends a budget.

Walks the URL resolver, finds each view an anonymous caller can reach whose
code checks a password (``check_password``, ``EmailProvider``) or a magic code
(``MagicCodeProvider``), and requires the per-account budget that fits it
(FORK.md row 223), unless the view is allowlisted with a reason. A new or
upstream route that checks a credential without one fails here.
"""

import inspect
import re

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.views import View
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

pytestmark = pytest.mark.unit

PASSWORD_CHECK = re.compile(r"\bcheck_password\(|\bEmailProvider\(")
MAGIC_CHECK = re.compile(r"\bMagicCodeProvider\(")

# Views that reach a credential check without a per-account budget, and why.
ALLOWLIST = {}

# The God Mode views gate themselves through this call in `_throttled`.
ADMIN_GATE = "admin_signin_throttles_allow("
# The magic-code generation endpoints spend the magic budget in `post`.
MAGIC_GATE = 'account_throttle.spend("magic"'


def _views(patterns, prefix=""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _views(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            view = getattr(pattern.callback, "view_class", None) or getattr(pattern.callback, "cls", None)
            if view is not None:
                yield prefix + str(pattern.pattern), view


def _anonymous(view):
    if issubclass(view, APIView):
        return any(permission is AllowAny for permission in view.permission_classes)
    return issubclass(view, View)


def _name(view):
    return f"{view.__module__}.{view.__qualname__}"


def _credential_views():
    found = {}
    for route, view in _views(get_resolver().url_patterns):
        if not _anonymous(view):
            continue
        try:
            source = inspect.getsource(view)
        except (OSError, TypeError):
            continue
        kinds = set()
        if PASSWORD_CHECK.search(source):
            kinds.add("password")
        if MAGIC_CHECK.search(source):
            kinds.add("magic")
        if kinds:
            found[_name(view)] = (route, view, kinds, source)
    return found


def _budgets(view, source):
    budgets = set()
    post = getattr(view, "post", None)
    if getattr(post, "signin_budget", None):
        budgets.add(post.signin_budget)
    if ADMIN_GATE in source:
        budgets.add("admin")
    if MAGIC_GATE in source:
        budgets.add("magic")
    return budgets


def test_every_anonymous_credential_check_spends_the_right_budget():
    missing = []
    for name, (route, view, kinds, source) in sorted(_credential_views().items()):
        if name in ALLOWLIST:
            continue
        budgets = _budgets(view, source)
        if "admin" in budgets:
            # God Mode: its own budget, whatever it checks.
            continue
        if "password" in kinds and "account" not in budgets:
            missing.append(f"{route} ({name}): password check without the account budget")
        if "magic" in kinds and "magic" not in budgets:
            missing.append(f"{route} ({name}): magic code without the magic budget")
    assert missing == []


def test_the_scan_sees_every_known_sign_in_route():
    names = set(_credential_views())
    expected = {
        "plane.authentication.views.app.email.SignInAuthEndpoint",
        "plane.authentication.views.app.email.SignUpAuthEndpoint",
        "plane.authentication.views.space.email.SignInAuthSpaceEndpoint",
        "plane.authentication.views.space.email.SignUpAuthSpaceEndpoint",
        "plane.authentication.views.app.magic.MagicGenerateEndpoint",
        "plane.authentication.views.app.magic.MagicSignInEndpoint",
        "plane.authentication.views.app.magic.MagicSignUpEndpoint",
        "plane.authentication.views.space.magic.MagicGenerateSpaceEndpoint",
        "plane.authentication.views.space.magic.MagicSignInSpaceEndpoint",
        "plane.authentication.views.space.magic.MagicSignUpSpaceEndpoint",
        "plane.license.api.views.admin.InstanceAdminSignInEndpoint",
    }
    assert expected <= names


def test_god_mode_sign_up_is_gated_too():
    from plane.license.api.views.admin import InstanceAdminSignUpEndpoint

    assert ADMIN_GATE in inspect.getsource(InstanceAdminSignUpEndpoint)


def test_signed_in_credential_checks_are_out_of_scope():
    """In-session password checks need a session; they are not in this inventory."""
    names = set(_credential_views())
    assert "plane.authentication.views.common.ChangePasswordEndpoint" not in names


def test_the_allowlist_has_no_stale_entries():
    assert set(ALLOWLIST) <= set(_credential_views())
