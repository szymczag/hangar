# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import os
from functools import wraps

# Third party imports
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle
from rest_framework import status
from rest_framework.response import Response

# Django imports
from django.http import HttpResponseRedirect

# Module imports
from plane.authentication.adapter.error import (
    AuthenticationException,
    AUTHENTICATION_ERROR_CODES,
)
from plane.authentication.account_throttle import account_signin_throttle_allows
from plane.authentication.utils.host import base_host
from plane.utils.path_validator import get_safe_redirect_url


class AuthenticationThrottle(SimpleRateThrottle):
    # Rate is configurable per-deployment via the AUTHENTICATION_RATE_LIMIT
    # env var (DRF format: "<num>/<period>" where period is second/minute/hour/day).
    rate = os.environ.get("AUTHENTICATION_RATE_LIMIT", "10/minute")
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


def signin_throttles_allow(request, identifier):
    """Fork (see FORK.md): the per-address limit, then the per-account one.

    Both are spent before any lookup or credential check. A request the
    per-address limit refuses spends nothing of the account's budget; one the
    account budget refuses has still spent its per-address unit.
    """
    return authentication_throttle_allows(request) and account_signin_throttle_allows(request, identifier)


def throttle_auth_redirect(*, is_app=False, is_space=False):
    """Rate-limit a redirect-based authentication POST before any DB work.

    Applies the per-address limit and the per-account limit on the submitted
    ``email``; either refusal is the same redirect.
    """
    if is_app == is_space:
        raise ValueError("exactly one authentication surface must be selected")

    def decorator(post_method):
        @wraps(post_method)
        def wrapper(self, request, *args, **kwargs):
            if not signin_throttles_allow(request, request.POST.get("email")):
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

        return wrapper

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
    rate = os.environ.get("ADMIN_WEBAUTHN_OPTIONS_RATE", "10/minute")
    scope = "admin_webauthn_options"


class AdminWebAuthnVerifyThrottle(_AdminWebAuthnThrottle):
    rate = os.environ.get("ADMIN_WEBAUTHN_VERIFY_RATE", "10/minute")
    scope = "admin_webauthn_verify"


class AdminWebAuthnRegisterThrottle(_AdminWebAuthnThrottle):
    rate = os.environ.get("ADMIN_WEBAUTHN_REGISTER_RATE", "10/minute")
    scope = "admin_webauthn_register"
