# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from functools import wraps
from urllib.parse import urlencode, urljoin

# Third party imports
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle
from rest_framework import status
from rest_framework.response import Response

# Django imports
from django.conf import settings
from django.http import HttpResponseRedirect

# Module imports
from plane.authentication.adapter.error import (
    AuthenticationException,
    AUTHENTICATION_ERROR_CODES,
)
from plane.authentication import account_throttle
from plane.authentication.utils.host import base_host
from plane.authentication.utils.password_reset import space_reset_page
from plane.utils.path_validator import get_safe_redirect_url


class AuthenticationThrottle(SimpleRateThrottle):
    # Rate is configurable per-deployment via the AUTHENTICATION_RATE_LIMIT
    # env var (DRF format: "<num>/<period>" where period is second/minute/hour/day),
    # validated at startup in plane.settings.common.
    rate = settings.AUTHENTICATION_RATE_LIMIT
    scope = "authentication"

    def get_cache_key(self, request, view):
        # Key on the client IP for every caller, signed in or not.
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

    def throttle_failure_view(self, request, *args, **kwargs):
        try:
            raise AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                error_message="RATE_LIMIT_EXCEEDED",
            )
        except AuthenticationException as e:
            return Response(e.get_error_dict(), status=status.HTTP_429_TOO_MANY_REQUESTS)


def authentication_throttle_allows(request):
    """
    Apply AuthenticationThrottle to a plain django.views.View request.

    DRF's throttle_classes only run inside APIView.initial(); the magic
    sign-in / sign-up endpoints extend django.views.View to return
    HttpResponseRedirect from a form POST flow, so they need a manual
    throttle check. Returns True if the request is allowed through,
    False if it should be rejected with a RATE_LIMIT_EXCEEDED error.
    """
    throttle = AuthenticationThrottle()
    # SimpleRateThrottle.allow_request only reads request.META and
    # request.user, both available on a plain Django HttpRequest.
    return throttle.allow_request(request, None)


def signin_throttles_allow(request, identifier, budget="account"):
    """Fork (see FORK.md): the per-address limit, then one per-account budget.

    Both are spent before any lookup or credential check. A request the
    per-address limit refuses spends nothing of the account's budget; one the
    account budget refuses has still spent its per-address unit.
    """
    return authentication_throttle_allows(request) and account_throttle.spend(budget, identifier)


def admin_signin_throttles_allow(request, identifier):
    """Fork (see FORK.md): God Mode's limits.

    Per address, then the God Mode budget, which the app and published boards
    never touch, so exhausting the application budget cannot lock the console.
    An allowed attempt also records one unit of the application budget (the
    administrator's password works there too) without being refused by it.
    """
    if not signin_throttles_allow(request, identifier, budget="admin"):
        return False
    account_throttle.spend("account", identifier)
    return True


def account_budget_refusal(view, request):
    """Refuse a DRF request exactly as the per-address throttle does.

    ``Throttled`` goes through the authentication exception handler, so the
    status and body match; the wait is the per-address window, not anything
    derived from the account's history.
    """
    view.throttled(request, AuthenticationThrottle().duration)


def _mark(wrapper, budget):
    # The marker the route inventory test reads (test_signin_budget_inventory.py).
    # Only the gates below set it, on the handler they gate.
    wrapper.signin_budget = budget
    return wrapper


def throttle_account_budget(budget):
    """Gate a DRF POST on one per-account budget, keyed on ``request.data["email"]``.

    Runs inside the handler, so after the view's per-address ``throttle_classes``:
    a request they refuse never gets here and spends nothing.
    """
    if budget not in account_throttle.BUDGETS:
        raise ValueError(f"unknown budget {budget!r}")

    def decorator(post_method):
        @wraps(post_method)
        def wrapper(self, request, *args, **kwargs):
            data = request.data
            email = data.get("email") if hasattr(data, "get") else None
            if not account_throttle.spend(budget, email):
                account_budget_refusal(self, request)
            return post_method(self, request, *args, **kwargs)

        return _mark(wrapper, budget)

    return decorator


def throttle_admin_redirect(post_method):
    """Gate a God Mode form POST: per address, then the God Mode budget.

    The refusal is the console's redirect carrying ``RATE_LIMIT_EXCEEDED``.
    """

    @wraps(post_method)
    def wrapper(self, request, *args, **kwargs):
        if not admin_signin_throttles_allow(request, request.POST.get("email")):
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                error_message="RATE_LIMIT_EXCEEDED",
            )
            return HttpResponseRedirect(
                urljoin(base_host(request=request, is_admin=True), "?" + urlencode(exc.get_error_dict()))
            )
        return post_method(self, request, *args, **kwargs)

    return _mark(wrapper, "admin")


def throttle_auth_redirect(*, is_app=False, is_space=False, budget="account"):
    """Rate-limit a redirect-based authentication POST before any DB work.

    Applies the per-address limit and the per-account ``budget`` (see
    plane.authentication.account_throttle) on the submitted ``email``; either
    refusal is the same redirect.
    """
    if is_app == is_space:
        raise ValueError("exactly one authentication surface must be selected")
    if budget not in ("account", "magic"):
        raise ValueError("budget must be 'account' or 'magic'")

    def decorator(post_method):
        @wraps(post_method)
        def wrapper(self, request, *args, **kwargs):
            if not signin_throttles_allow(request, request.POST.get("email"), budget=budget):
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                    error_message="RATE_LIMIT_EXCEEDED",
                )
                return HttpResponseRedirect(
                    get_safe_redirect_url(
                        base_url=base_host(request=request, is_app=is_app, is_space=is_space),
                        next_path=request.POST.get("next_path"),
                        params=exc.get_error_dict(),
                    )
                )
            return post_method(self, request, *args, **kwargs)

        return _mark(wrapper, budget)

    return decorator


class PasswordResetThrottle(SimpleRateThrottle):
    """Fork (see FORK.md): per-address limit on setting a password from a reset link.

    Its own scope, so a person finishing a reset never spends the sign-in
    limit and a run against the reset form never locks sign-in.
    """

    rate = settings.PASSWORD_RESET_RATE_LIMIT
    scope = "password_reset"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


def _mark_gate(wrapper, gate):
    # The marker the route inventory test reads for gates that are not
    # per-account sign-in budgets: "reset_token" or "session".
    wrapper.password_gate = gate
    return wrapper


def throttle_reset_redirect(*, is_app=False, is_space=False):
    """Fork (see FORK.md): gate the form POST that sets a password from a reset link.

    Per address, before the link is decoded or checked. The refusal is the
    reset page's redirect carrying ``RATE_LIMIT_EXCEEDED``, as for an invalid link.
    """
    if is_app == is_space:
        raise ValueError("exactly one authentication surface must be selected")

    def decorator(post_method):
        @wraps(post_method)
        def wrapper(self, request, *args, **kwargs):
            if not PasswordResetThrottle().allow_request(request, None):
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                    error_message="RATE_LIMIT_EXCEEDED",
                )
                params = urlencode(exc.get_error_dict())
                if is_app:
                    url = urljoin(base_host(request=request, is_app=True), "accounts/reset-password?" + params)
                else:
                    url = space_reset_page(request, exc.get_error_dict())
                return HttpResponseRedirect(url)
            return post_method(self, request, *args, **kwargs)

        return _mark_gate(wrapper, "reset_token")

    return decorator


def throttle_session_password(field):
    """Fork (see FORK.md): gate a signed-in handler that checks the current password.

    A request that submits ``field`` (the current password) spends one unit of
    the signed-in account's ``SESSION_PASSWORD_RATE_LIMIT`` budget before the
    handler runs, wherever the request comes from. A request without it cannot
    reach a password check and spends nothing. The refusal is DRF's 429
    ``RATE_LIMIT_EXCEEDED``.
    """

    def decorator(method):
        @wraps(method)
        def wrapper(self, request, *args, **kwargs):
            data = request.data
            submitted = data.get(field) if hasattr(data, "get") else None
            user_id = getattr(request.user, "id", None)
            if submitted and user_id is not None and not account_throttle.spend_session_password(user_id):
                self.throttled(request, account_throttle.session_password_rate()[1])
            return method(self, request, *args, **kwargs)

        # The inventory checks that the handler reads this field.
        wrapper.password_field = field
        return _mark_gate(wrapper, "session")

    return decorator


class EmailVerificationThrottle(UserRateThrottle):
    """
    Throttle for email verification code generation.
    Limits to 3 requests per hour per user to prevent abuse.
    """

    rate = "3/hour"
    scope = "email_verification"

    def throttle_failure_view(self, request, *args, **kwargs):
        try:
            raise AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                error_message="RATE_LIMIT_EXCEEDED",
            )
        except AuthenticationException as e:
            return Response(e.get_error_dict(), status=status.HTTP_429_TOO_MANY_REQUESTS)


class SetPasswordThrottle(UserRateThrottle):
    """
    Fork (see FORK.md): per-account limit on setting a first password.

    `POST /auth/set-password/` is session-only, so the default AnonRateThrottle
    never applies to it. AuthenticationThrottle bounds it per client address;
    this bounds it per account, so one session cannot keep submitting candidate
    passwords from many addresses. An account sets a first password once, and
    the web form refuses a weak one before it is sent, so a handful an hour is
    generous for a person.
    """

    rate = "10/hour"
    scope = "set_password"

    def throttle_failure_view(self, request, *args, **kwargs):
        try:
            raise AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                error_message="RATE_LIMIT_EXCEEDED",
            )
        except AuthenticationException as e:
            return Response(e.get_error_dict(), status=status.HTTP_429_TOO_MANY_REQUESTS)


class _AdminWebAuthnThrottle(AnonRateThrottle):
    """Base for the console's second-factor endpoints.

    Anonymous rather than user-scoped, because the caller is not logged in
    during the pending flow. Each subclass takes its own scope so a failing
    second-factor loop cannot exhaust the shared "authentication" bucket and
    lock the administrator out of the password step as well.
    """

    def throttle_failure_view(self, request, *args, **kwargs):
        try:
            raise AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
                error_message="RATE_LIMIT_EXCEEDED",
            )
        except AuthenticationException as e:
            return Response(e.get_error_dict(), status=status.HTTP_429_TOO_MANY_REQUESTS)


class AdminWebAuthnOptionsThrottle(_AdminWebAuthnThrottle):
    rate = settings.ADMIN_WEBAUTHN_OPTIONS_RATE
    scope = "admin_webauthn_options"


class AdminWebAuthnVerifyThrottle(_AdminWebAuthnThrottle):
    rate = settings.ADMIN_WEBAUTHN_VERIFY_RATE
    scope = "admin_webauthn_verify"


class AdminWebAuthnRegisterThrottle(_AdminWebAuthnThrottle):
    rate = settings.ADMIN_WEBAUTHN_REGISTER_RATE
    scope = "admin_webauthn_register"
