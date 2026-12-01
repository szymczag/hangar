# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every route that checks a credential or handles a password reset carries its gate.

Walks the URL resolver. For every HTTP method handler of every view, it collects
the names the handler's compiled code uses (attribute and global names, and
string constants, so ``getattr(user, "check_password")`` counts as much as
``user.check_password(...)``), together with those of every other method of
every class in the view's MRO and of every module-level function in ``plane``
they call, directly or through another such function. Then:

- A view a caller without a session can reach that uses a password checker
  (``check_password``, ``EmailProvider``) or a magic-code checker
  (``MagicCodeProvider``) needs the per-account budget that fits it (FORK.md
  row 223); one that issues a password reset email needs the ``reset`` budget,
  one that checks a reset link (``check_token``) needs the per-address reset
  gate, and one that calls ``authenticate`` needs a sign-in budget (row 224).
- A view that needs a session and uses ``check_password``, ``check_token`` or
  ``authenticate`` needs the per-account in-session gate (row 224), and the
  gate must name a request field the handler reads.

The gate is read from the ``signin_budget``, ``password_gate`` and
``password_field`` markers that only the gating decorators in
plane.authentication.rate_limit set on the handler they gate, not from the
source text. Anything else is allowlisted only with a reason.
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

# Checker name -> the kind of check it is.
ANONYMOUS_CHECKERS = {
    "check_password": "password",
    "EmailProvider": "password",
    "MagicCodeProvider": "magic",
    "check_token": "reset_confirm",
    "authenticate": "authenticate",
    "generate_password_token": "reset_request",
    "forgot_password": "reset_request",
    "send_password_reset_email": "reset_request",
    # By dotted name too, as send_task() or a signature would spell it.
    "plane.bgtasks.forgot_password_task.send_password_reset_email": "reset_request",
    "plane.bgtasks.forgot_password_task.forgot_password": "reset_request",
}
SESSION_CHECKERS = {
    "check_password": "session_password",
    "check_token": "session_password",
    "authenticate": "session_password",
}
SIGN_IN_BUDGETS = {"account", "magic", "admin"}

_IDP_CALLBACK = (
    "identity-provider callback: authenticate() exchanges a one-time authorization code "
    "bound to this browser's server-side state; the provider checks the credentials and "
    "no Hangar password or magic code is checked here."
)
_SAML_CALLBACK = (
    "SAML assertion consumer: authenticate() verifies the identity provider's signed "
    "assertion for a pending request; no Hangar password or magic code is checked here."
)

# An allowlist entry names the view, the kinds of check its reason covers, and
# the reason. Any other kind of check found in that view is still reported.
_IDP_ALLOWED = ({"authenticate"}, _IDP_CALLBACK)
_SAML_ALLOWED = ({"authenticate"}, _SAML_CALLBACK)

# Views reachable without a session that use a checker without its gate, and why.
ALLOWLIST = {
    "plane.authentication.views.app.google.GoogleCallbackEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.space.google.GoogleCallbackSpaceEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.app.github.GitHubCallbackEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.space.github.GitHubCallbackSpaceEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.app.gitlab.GitLabCallbackEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.space.gitlab.GitLabCallbackSpaceEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.app.gitea.GiteaCallbackEndpoint": _IDP_ALLOWED,
    "plane.authentication.views.space.gitea.GiteaCallbackSpaceEndpoint": _IDP_ALLOWED,
    "plane.ext.auth.views.oidc.OIDCCallbackEndpoint": _IDP_ALLOWED,
    "plane.ext.auth.views.oidc.OIDCCallbackSpaceEndpoint": _IDP_ALLOWED,
    "plane.ext.auth.views.saml.SAMLCallbackEndpoint": _SAML_ALLOWED,
}

# Views that need a session and use a checker without the in-session gate, and why.
SESSION_ALLOWLIST = {
    "plane.app.views.user.email_security.EmailSecurityChallengeVerifyEndpoint": (
        {"session_password"},
        "check_password compares an emailed OpenPGP challenge code with its hash, not the "
        "account password; each challenge allows MAX_CHALLENGE_ATTEMPTS checks and the "
        "endpoint has a per-user throttle (OpenPGPVerifyThrottle).",
    ),
}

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


def _code_names(code):
    """Attribute and global names, and string constants, of a code object and those nested in it."""
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= _code_names(constant)
        elif isinstance(constant, str):
            names.add(constant)
    return names


def _functions(function, seen):
    """The function and every ``plane`` function it reaches by global name, unwrapped."""
    function = inspect.unwrap(function)
    if not inspect.isfunction(function) or function in seen:
        return
    seen.add(function)
    yield function
    for name in _code_names(function.__code__):
        target = function.__globals__.get(name)
        if inspect.isfunction(target) and (target.__module__ or "").startswith("plane."):
            yield from _functions(target, seen)


def _names(function, seen):
    names = set()
    for reached in _functions(function, seen):
        names |= _code_names(reached.__code__)
    return names


def _source(function):
    text = ""
    for reached in _functions(function, set()):
        try:
            text += inspect.getsource(reached)
        except (OSError, TypeError):
            pass
    return text


def _kinds(names, anonymous):
    checkers = ANONYMOUS_CHECKERS if anonymous else SESSION_CHECKERS
    return {kind for name, kind in checkers.items() if name in names}


def _reads_field(handler, field):
    """True when the handler, or a plane function it calls, reads ``field`` from a mapping."""
    quoted = re.escape(field)
    pattern = re.compile(rf"""\.get\(\s*["']{quoted}["']|\[\s*["']{quoted}["']\s*\]""")
    return bool(pattern.search(_source(handler)))


def _view_findings(route, view, anonymous):
    """(route, view name, method, kinds, signin_budget, password_gate, field_read) per handler that needs a gate."""
    findings = []
    handlers = {m: getattr(view, m) for m in view.http_method_names if m != "options" and hasattr(view, m)}
    # Every method of every class in the view's MRO, inherited ones included,
    # except the handlers themselves (checked one by one below).
    helper_names = set()
    seen = set()
    for klass in view.__mro__:
        for attribute, member in vars(klass).items():
            if attribute in handlers or not inspect.isfunction(member):
                continue
            helper_names |= _names(member, seen)
    helper_kinds = _kinds(helper_names, anonymous)
    for method, handler in handlers.items():
        kinds = _kinds(_names(handler, set()), anonymous)
        if method not in SAFE_METHODS:
            kinds |= helper_kinds
        if kinds:
            field = getattr(handler, "password_field", None)
            findings.append(
                (
                    route,
                    _name(view),
                    method,
                    kinds,
                    getattr(handler, "signin_budget", None),
                    getattr(handler, "password_gate", None),
                    field is not None and _reads_field(handler, field),
                )
            )
    return findings


def _all_findings():
    findings = []
    for route, view in _views(get_resolver().url_patterns):
        findings.extend(_view_findings(route, view, _reachable_without_session(view)))
    return findings


def _anonymous(findings):
    return [f for f in findings if "session_password" not in f[3]]


def _session(findings):
    return [f for f in findings if "session_password" in f[3]]


def _allowed(allowlist, name):
    """The kinds of check an allowlist entry excuses in that view, and no other."""
    entry = allowlist.get(name)
    return set(entry[0]) if entry else set()


def _missing(findings):
    missing = []
    for route, name, method, kinds, budget, gate, field_read in findings:
        where = f"{method.upper()} {route} ({name})"
        if "session_password" in kinds:
            if not kinds - _allowed(SESSION_ALLOWLIST, name):
                continue
            if gate != "session":
                missing.append(f"{where}: in-session password check without the session gate")
            elif not field_read:
                missing.append(f"{where}: the session gate names a field the handler does not read")
            continue
        kinds = kinds - _allowed(ALLOWLIST, name)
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
        if "authenticate" in kinds and budget not in SIGN_IN_BUDGETS:
            missing.append(f"{where}: authenticate without a sign-in budget")
    return missing


def test_every_credential_check_without_a_session_spends_the_right_budget():
    assert _missing(_anonymous(_all_findings())) == []


def test_every_in_session_password_check_carries_the_session_gate():
    assert _missing(_session(_all_findings())) == []


def test_the_scan_sees_every_known_sign_in_route():
    found = {(name, method) for _, name, method, *_ in _anonymous(_all_findings())}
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
    found = {(name, method) for _, name, method, *_ in _session(_all_findings())}
    assert SESSION_EXPECTED <= found


def test_the_hashed_code_check_is_seen_and_allowlisted_explicitly():
    """The OpenPGP challenge's ``check_password(code, digest)`` is found by name and needs its entry."""
    name = "plane.app.views.user.email_security.EmailSecurityChallengeVerifyEndpoint"
    findings = [f for f in _session(_all_findings()) if f[1] == name]

    assert findings, "the scan no longer sees the module-level check_password"
    assert all(f[5] is None for f in findings)
    allowlisted = SESSION_ALLOWLIST.pop(name)
    try:
        assert _missing(findings) != []
    finally:
        SESSION_ALLOWLIST[name] = allowlisted


def test_a_checker_is_found_however_the_call_is_written():
    """By name, not by call syntax: aliases, getattr and module-level forms all count."""

    def aliased(self, request):
        check = request.user.check_password
        return check(request.data.get("password"))

    def by_getattr(self, request):
        return getattr(request.user, "check_password")(request.data.get("password"))

    def module_level(self, request):
        from django.contrib.auth.hashers import check_password

        return check_password(request.data.get("password"), request.user.password)

    def token(self, request):
        return self.generator.check_token(request.user, request.data.get("token"))

    def django_authenticate(self, request):
        from django.contrib.auth import authenticate

        return authenticate(request, password=request.data.get("password"))

    def reset_by_dotted_name(self, request):
        from celery import current_app

        return current_app.send_task(
            "plane.bgtasks.forgot_password_task.send_password_reset_email", args=(request.data.get("email"), "app")
        )

    for handler in (aliased, by_getattr, module_level, token, django_authenticate):
        view = type("Probe", (APIView,), {"post": handler, "__module__": "probe"})
        assert _missing(_view_findings("probe/", view, anonymous=False)) != [], handler.__name__
        assert _missing(_view_findings("probe/", view, anonymous=True)) != [], handler.__name__

    view = type("Probe", (APIView,), {"post": reset_by_dotted_name, "__module__": "probe"})
    assert _missing(_view_findings("probe/", view, anonymous=True)) == [
        "POST probe/ (probe.Probe): password reset request without the reset budget"
    ]


def _view_class(dotted):
    module_name, _, class_name = dotted.rpartition(".")
    return getattr(__import__(module_name, fromlist=[class_name]), class_name)


def _without_gate(view, method):
    """The view with ``method`` replaced by the undecorated handler: the gate removed."""
    return type(view.__name__, (view,), {method: inspect.unwrap(getattr(view, method)), "__module__": view.__module__})


def _with_wrong_field(view, method):
    """The view with its session gate naming a field the handler never reads."""
    handler = rate_limit.throttle_session_password("not_a_field_anyone_reads")(inspect.unwrap(getattr(view, method)))
    return type(view.__name__, (view,), {method: handler, "__module__": view.__module__})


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


@pytest.mark.parametrize("dotted,method", sorted(SESSION_EXPECTED))
def test_a_session_gate_on_the_wrong_field_fails_the_inventory(dotted, method):
    view = _view_class(dotted)
    expected = getattr(view, method).password_field

    assert _reads_field(getattr(view, method), expected)
    assert _missing(_view_findings("route/", _with_wrong_field(view, method), False)) != []


def test_a_bare_marker_is_not_mistaken_for_a_gate_on_the_wrong_route():
    """A reset budget does not satisfy a password check, nor a session gate a reset link."""
    findings = [
        ("r/", "x.SignIn", "post", {"password"}, "reset", None, False),
        ("r/", "x.Reset", "post", {"reset_confirm"}, None, "session", True),
        ("r/", "x.Forgot", "post", {"reset_request"}, "account", None, False),
        ("r/", "x.Change", "post", {"session_password"}, None, "reset_token", False),
        ("r/", "x.OAuth", "get", {"authenticate"}, "reset", None, False),
    ]
    assert len(_missing(findings)) == 5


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
    gated = rate_limit.throttle_session_password("password")(handler)
    assert (gated.password_gate, gated.password_field) == ("session", "password")
    assert not hasattr(handler, "signin_budget")
    assert not hasattr(handler, "password_gate")
    assert not hasattr(handler, "password_field")


def test_views_that_need_a_session_are_out_of_the_anonymous_inventory():
    """In-session password checks need a session; the session gate covers them instead."""
    names = {name for _, name, *_ in _anonymous(_all_findings())}
    assert "plane.authentication.views.common.ChangePasswordEndpoint" not in names
    assert "plane.app.views.user.email_security.EmailSecurityKeyEndpoint" not in names


def test_the_allowlists_have_no_stale_or_broader_than_needed_entries():
    """Every entry names kinds that are actually found in its view, and gives a reason."""
    findings = _all_findings()
    for allowlist, scoped in ((ALLOWLIST, _anonymous(findings)), (SESSION_ALLOWLIST, _session(findings))):
        for name, (kinds, reason) in allowlist.items():
            found = set().union(*[f[3] for f in scoped if f[1] == name])
            assert kinds and kinds <= found, f"{name}: allowlisted {sorted(kinds)}, found {sorted(found)}"
            assert reason.strip(), name


def test_an_allowlist_entry_excuses_only_its_kinds():
    """A password check added to an allowlisted identity-provider callback is still reported."""
    from plane.authentication.views.app.google import GoogleCallbackEndpoint as view

    assert _missing(_view_findings("auth/google/callback/", view, anonymous=True)) == []

    original = view.get

    def get(self, request, *args, **kwargs):
        if not request.user.check_password(request.GET.get("password")):
            return None
        return original(self, request, *args, **kwargs)

    probe = type(view.__name__, (view,), {"get": get, "__module__": view.__module__})
    assert _name(probe) in ALLOWLIST
    missing = _missing(_view_findings("auth/google/callback/", probe, anonymous=True))
    assert missing and all("password check" in line for line in missing)


def test_a_session_allowlist_entry_excuses_only_its_kinds():
    findings = [
        (
            "r/",
            "plane.app.views.user.email_security.EmailSecurityChallengeVerifyEndpoint",
            "post",
            {"session_password"},
            None,
            None,
            False,
        )
    ]
    assert _missing(findings) == []
    findings = [
        (
            "r/",
            "plane.authentication.views.app.google.GoogleCallbackEndpoint",
            "get",
            {"authenticate", "magic"},
            None,
            None,
            False,
        )
    ]
    assert _missing(findings) == [
        "GET r/ (plane.authentication.views.app.google.GoogleCallbackEndpoint): magic code without the magic budget"
    ]
