# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every route reachable without a session that checks a credential spends a budget.

Walks the URL resolver. For every HTTP method handler of every view a caller
without a session can reach, it looks for a password check (``check_password``,
``EmailProvider``) or a magic-code check (``MagicCodeProvider``) in the handler
or in any other method of any class in the view's MRO, and requires the
per-account budget that fits it (FORK.md row 223). The budget is read from the
``signin_budget`` marker that only the gating decorators in
plane.authentication.rate_limit set on the handler they gate, not from the
source text. A view is allowlisted only with a reason.
"""

import inspect
import re

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.urls import URLPattern, URLResolver, get_resolver
from django.views import View
from rest_framework.exceptions import APIException
from rest_framework.request import Request
from rest_framework.views import APIView

from plane.authentication import rate_limit

pytestmark = pytest.mark.unit

PASSWORD_CHECK = re.compile(r"\bcheck_password\(|\bEmailProvider\(")
MAGIC_CHECK = re.compile(r"\bMagicCodeProvider\(")

# Views reachable without a session that check a credential without a
# per-account budget, and why. Empty: every such view is gated.
ALLOWLIST = {}

# Handlers that never check a credential, whatever the view's other methods do.
SAFE_METHODS = {"get", "head", "options", "trace"}


def _views(patterns, prefix=""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _views(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            view = getattr(pattern.callback, "view_class", None) or getattr(pattern.callback, "cls", None)
            if view is not None:
                yield prefix + str(pattern.pattern), view


def _reachable_without_session(view):
    """True unless every permission class refuses a caller with no session.

    A plain Django view has no permission classes: anyone can reach it. A DRF
    view is asked as an anonymous caller would be; anything other than a clean
    refusal counts as reachable, so the inventory errs towards including a view.
    """
    if not issubclass(view, APIView):
        return issubclass(view, View)
    django_request = RequestFactory().post("/")
    django_request.user = AnonymousUser()
    request = Request(django_request)
    request.user = AnonymousUser()
    instance = view()
    instance.request = request
    instance.kwargs = {}
    instance.args = ()
    for permission_class in view.permission_classes:
        try:
            if not permission_class().has_permission(request, instance):
                return False
        except APIException:
            return False
        except Exception:
            continue
    return True


def _name(view):
    return f"{view.__module__}.{view.__qualname__}"


def _kinds(source):
    kinds = set()
    if PASSWORD_CHECK.search(source):
        kinds.add("password")
    if MAGIC_CHECK.search(source):
        kinds.add("magic")
    return kinds


def _handler_findings():
    """(route, view name, method, credential kinds, marker) for every handler that checks one."""
    findings = []
    for route, view in _views(get_resolver().url_patterns):
        if not _reachable_without_session(view):
            continue
        handlers = {m: getattr(view, m) for m in view.http_method_names if m != "options" and hasattr(view, m)}
        # Every method of every class in the view's MRO, inherited ones included,
        # except the handlers themselves (checked one by one below).
        helper_source = ""
        for klass in view.__mro__:
            for attribute, member in vars(klass).items():
                if attribute in handlers or not inspect.isfunction(member):
                    continue
                try:
                    helper_source += inspect.getsource(inspect.unwrap(member))
                except (OSError, TypeError):
                    pass
        helper_kinds = _kinds(helper_source)
        for method, handler in handlers.items():
            try:
                kinds = _kinds(inspect.getsource(inspect.unwrap(handler)))
            except (OSError, TypeError):
                kinds = set()
            if method not in SAFE_METHODS:
                kinds |= helper_kinds
            if kinds:
                findings.append((route, _name(view), method, kinds, getattr(handler, "signin_budget", None)))
    return findings


def test_every_credential_check_without_a_session_spends_the_right_budget():
    missing = []
    for route, name, method, kinds, budget in _handler_findings():
        if name in ALLOWLIST:
            continue
        if budget == "admin":
            # God Mode: its own budget, whatever it checks.
            continue
        if "password" in kinds and budget != "account":
            missing.append(f"{method.upper()} {route} ({name}): password check without the account budget")
        if "magic" in kinds and budget != "magic":
            missing.append(f"{method.upper()} {route} ({name}): magic code without the magic budget")
    assert missing == []


def test_the_scan_sees_every_known_sign_in_route():
    found = {(name, method) for _, name, method, _, _ in _handler_findings()}
    expected = {
        ("plane.authentication.views.app.email.SignInAuthEndpoint", "post"),
        ("plane.authentication.views.app.email.SignUpAuthEndpoint", "post"),
        ("plane.authentication.views.space.email.SignInAuthSpaceEndpoint", "post"),
        ("plane.authentication.views.space.email.SignUpAuthSpaceEndpoint", "post"),
        ("plane.authentication.views.app.magic.MagicGenerateEndpoint", "post"),
        ("plane.authentication.views.app.magic.MagicSignInEndpoint", "post"),
        ("plane.authentication.views.app.magic.MagicSignUpEndpoint", "post"),
        ("plane.authentication.views.space.magic.MagicGenerateSpaceEndpoint", "post"),
        ("plane.authentication.views.space.magic.MagicSignInSpaceEndpoint", "post"),
        ("plane.authentication.views.space.magic.MagicSignUpSpaceEndpoint", "post"),
        ("plane.license.api.views.admin.InstanceAdminSignInEndpoint", "post"),
    }
    assert expected <= found


def test_god_mode_sign_up_is_gated_by_the_admin_budget():
    from plane.license.api.views.admin import InstanceAdminSignUpEndpoint

    assert InstanceAdminSignUpEndpoint.post.signin_budget == "admin"


def test_only_the_gates_set_the_marker():
    """The marker names the budget the gate spends; a bare attribute would not gate."""

    def handler(self, request):
        return None

    assert rate_limit.throttle_auth_redirect(is_app=True, budget="magic")(handler).signin_budget == "magic"
    assert rate_limit.throttle_account_budget("magic")(handler).signin_budget == "magic"
    assert rate_limit.throttle_admin_redirect(handler).signin_budget == "admin"
    assert not hasattr(handler, "signin_budget")


def test_views_that_need_a_session_are_out_of_scope():
    """In-session password checks need a session; they are not in this inventory."""
    names = {name for _, name, _, _, _ in _handler_findings()}
    assert "plane.authentication.views.common.ChangePasswordEndpoint" not in names
    assert "plane.app.views.user.email_security.EmailSecurityKeyEndpoint" not in names


def test_the_allowlist_has_no_stale_entries():
    names = {name for _, name, _, _, _ in _handler_findings()}
    assert set(ALLOWLIST) <= names
