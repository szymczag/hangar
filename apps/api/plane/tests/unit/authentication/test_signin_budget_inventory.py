# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every route that checks a credential or handles a password reset carries its gate.

Walks the URL resolver. For every HTTP method handler of every view, it reads
the source of the handler, of every other method of every class in the view's
MRO, and of every module-level function in ``plane`` they call, directly or
through another such function. Then:

- A view a caller without a session can reach that checks a password
  (``check_password``, ``EmailProvider``) or a magic code
  (``MagicCodeProvider``) needs the per-account budget that fits it (FORK.md
  row 223); one that issues a password reset email needs the ``reset`` budget,
  and one that checks a reset link needs the per-address reset gate (row 224).
- A view that needs a session and checks the signed-in account's password
  (``.check_password(``) needs the per-account in-session gate (row 224).

The gate is read from the ``signin_budget`` and ``password_gate`` markers that
only the gating decorators in plane.authentication.rate_limit set on the handler
they gate, not from the source text. A view is allowlisted only with a reason.
"""

import inspect
import re
import types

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
RESET_REQUEST = re.compile(r"\bgenerate_password_token\(|\bforgot_password\.delay\(")
RESET_CONFIRM = re.compile(r"\.check_token\(")
# The signed-in account's own password, not a hashed code checked with the
# module-level ``check_password``.
SESSION_PASSWORD_CHECK = re.compile(r"\.check_password\(")

# Views reachable without a session that check a credential without a
# per-account budget, and why. Empty: every such view is gated.
ALLOWLIST = {}

# Views that need a session and check the account's password without the
# in-session gate, and why. Empty: every such view is gated.
SESSION_ALLOWLIST = {}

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


def _kinds(source, anonymous):
    kinds = set()
    if anonymous:
        if PASSWORD_CHECK.search(source):
            kinds.add("password")
        if MAGIC_CHECK.search(source):
            kinds.add("magic")
        if RESET_REQUEST.search(source):
            kinds.add("reset_request")
        if RESET_CONFIRM.search(source):
            kinds.add("reset_confirm")
    elif SESSION_PASSWORD_CHECK.search(source):
        kinds.add("session_password")
    return kinds


def _code_names(code):
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= _code_names(constant)
    return names


def _source(function, seen):
    """The function's source and that of every ``plane`` function it calls by global name."""
    function = inspect.unwrap(function)
    if not inspect.isfunction(function) or function in seen:
        return ""
    seen.add(function)
    try:
        source = inspect.getsource(function)
    except (OSError, TypeError):
        return ""
    for name in _code_names(function.__code__):
        target = function.__globals__.get(name)
        if inspect.isfunction(target) and (target.__module__ or "").startswith("plane."):
            source += _source(target, seen)
    return source


def _view_findings(route, view, anonymous):
    """(route, view name, method, kinds, signin_budget, password_gate) per handler that needs a gate."""
    findings = []
    handlers = {m: getattr(view, m) for m in view.http_method_names if m != "options" and hasattr(view, m)}
    # Every method of every class in the view's MRO, inherited ones included,
    # except the handlers themselves (checked one by one below).
    helper_source = ""
    seen = set()
    for klass in view.__mro__:
        for attribute, member in vars(klass).items():
            if attribute in handlers or not inspect.isfunction(member):
                continue
            helper_source += _source(member, seen)
    helper_kinds = _kinds(helper_source, anonymous)
    for method, handler in handlers.items():
        kinds = _kinds(_source(handler, set()), anonymous)
        if method not in SAFE_METHODS:
            kinds |= helper_kinds
        if kinds:
            findings.append(
                (
                    route,
                    _name(view),
                    method,
                    kinds,
                    getattr(handler, "signin_budget", None),
                    getattr(handler, "password_gate", None),
                )
            )
    return findings


def _all_findings():
    findings = []
    for route, view in _views(get_resolver().url_patterns):
        findings.extend(_view_findings(route, view, _reachable_without_session(view)))
    return findings


def _handler_findings():
    """(route, view name, method, credential kinds, marker) for every anonymous handler that checks one."""
    return [
        (route, name, method, kinds, budget)
        for route, name, method, kinds, budget, _ in _all_findings()
        if kinds - {"session_password"}
    ]


def _missing(findings):
    missing = []
    for route, name, method, kinds, budget, gate in findings:
        where = f"{method.upper()} {route} ({name})"
        if "session_password" in kinds:
            if name not in SESSION_ALLOWLIST and gate != "session":
                missing.append(f"{where}: in-session password check without the session gate")
            continue
        if name in ALLOWLIST:
            continue
        if "reset_request" in kinds and budget != "reset":
            missing.append(f"{where}: password reset request without the reset budget")
        if "reset_confirm" in kinds and gate != "reset_token":
            missing.append(f"{where}: reset link check without the reset gate")
        if budget == "admin":
            # God Mode: its own budget, whatever it checks.
            continue
        if "password" in kinds and budget != "account":
            missing.append(f"{where}: password check without the account budget")
        if "magic" in kinds and budget != "magic":
            missing.append(f"{where}: magic code without the magic budget")
    return missing


def test_every_credential_check_without_a_session_spends_the_right_budget():
    assert _missing([f for f in _all_findings() if "session_password" not in f[3]]) == []


def test_every_in_session_password_check_carries_the_session_gate():
    assert _missing([f for f in _all_findings() if "session_password" in f[3]]) == []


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
        ("plane.authentication.views.app.password_management.ForgotPasswordEndpoint", "post"),
        ("plane.authentication.views.space.password_management.ForgotPasswordSpaceEndpoint", "post"),
        ("plane.authentication.views.app.password_management.ResetPasswordEndpoint", "post"),
        ("plane.authentication.views.space.password_management.ResetPasswordSpaceEndpoint", "post"),
    }
    assert expected <= found


SESSION_EXPECTED = {
    ("plane.authentication.views.common.ChangePasswordEndpoint", "post"),
    ("plane.app.views.user.email_security.EmailSecurityKeyUploadEndpoint", "post"),
    ("plane.app.views.user.email_security.EmailSecurityKeyEndpoint", "delete"),
    ("plane.ext.views.instance_link_authorization.InstanceLinkAuthorizationEndpoint", "post"),
    ("plane.ext.views.instance_identity_import.InstanceIdentityImportEndpoint", "post"),
}


def test_the_scan_sees_every_known_in_session_password_check():
    found = {(name, method) for _, name, method, kinds, _, _ in _all_findings() if "session_password" in kinds}
    assert SESSION_EXPECTED <= found


def test_a_hashed_code_check_is_not_an_account_password_check():
    """The OpenPGP challenge compares a code with ``check_password(code, digest)``; it has its own limits."""
    found = {name for _, name, _, kinds, _, _ in _all_findings() if "session_password" in kinds}
    assert "plane.app.views.user.email_security.EmailSecurityChallengeVerifyEndpoint" not in found


def _view_class(dotted):
    module_name, _, class_name = dotted.rpartition(".")
    return getattr(__import__(module_name, fromlist=[class_name]), class_name)


def _without_gate(view, method):
    """The view with ``method`` replaced by the undecorated handler: the gate removed."""
    return type(view.__name__, (view,), {method: inspect.unwrap(getattr(view, method)), "__module__": view.__module__})


@pytest.mark.parametrize(
    "dotted,method",
    sorted(
        SESSION_EXPECTED
        | {
            ("plane.authentication.views.app.password_management.ForgotPasswordEndpoint", "post"),
            ("plane.authentication.views.space.password_management.ForgotPasswordSpaceEndpoint", "post"),
            ("plane.authentication.views.app.password_management.ResetPasswordEndpoint", "post"),
            ("plane.authentication.views.space.password_management.ResetPasswordSpaceEndpoint", "post"),
            ("plane.authentication.views.app.email.SignInAuthEndpoint", "post"),
            ("plane.authentication.views.app.magic.MagicSignInEndpoint", "post"),
        }
    ),
)
def test_removing_a_gate_fails_the_inventory(dotted, method):
    """Mutation check: each gated handler is flagged once its gate is stripped, and only then."""
    view = _view_class(dotted)
    anonymous = _reachable_without_session(view)

    assert _missing(_view_findings("route/", view, anonymous)) == []
    assert _missing(_view_findings("route/", _without_gate(view, method), anonymous)) != []


def test_a_bare_marker_is_not_mistaken_for_a_gate_on_the_wrong_route():
    """A reset budget does not satisfy a password check, nor a session gate a reset link."""
    findings = [
        ("r/", "x.SignIn", "post", {"password"}, "reset", None),
        ("r/", "x.Reset", "post", {"reset_confirm"}, None, "session"),
        ("r/", "x.Forgot", "post", {"reset_request"}, "account", None),
        ("r/", "x.Change", "post", {"session_password"}, None, "reset_token"),
    ]
    assert len(_missing(findings)) == 4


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
    assert rate_limit.throttle_account_budget("reset")(handler).signin_budget == "reset"
    assert rate_limit.throttle_reset_redirect(is_space=True)(handler).password_gate == "reset_token"
    assert rate_limit.throttle_session_password("password")(handler).password_gate == "session"
    assert not hasattr(handler, "signin_budget")
    assert not hasattr(handler, "password_gate")


def test_views_that_need_a_session_are_out_of_the_anonymous_inventory():
    """In-session password checks need a session; the session gate covers them instead."""
    names = {name for _, name, _, _, _ in _handler_findings()}
    assert "plane.authentication.views.common.ChangePasswordEndpoint" not in names
    assert "plane.app.views.user.email_security.EmailSecurityKeyEndpoint" not in names


def test_the_allowlists_have_no_stale_entries():
    names = {name for _, name, _, _, _ in _handler_findings()}
    assert set(ALLOWLIST) <= names
    session_names = {name for _, name, _, kinds, _, _ in _all_findings() if "session_password" in kinds}
    assert set(SESSION_ALLOWLIST) <= session_names
