# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from urllib.parse import urlencode, urljoin
import uuid

# Django imports
from django.http import HttpResponseRedirect
from django.views import View
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.contrib.auth.hashers import make_password
from django.db import transaction

# Third party imports
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny

# Module imports
from .base import BaseAPIView
from plane.license.api.permissions import InstanceAdminPermission
from plane.license.api.serializers import (
    InstanceAdminMeSerializer,
    InstanceAdminSerializer,
)
from plane.license.models import Instance, InstanceAdmin
from plane.db.models import User, Profile
from plane.utils.cache import cache_response, invalidate_cache
from django.conf import settings

from plane.authentication.rate_limit import admin_signin_throttles_allow
from plane.ext.auth.webauthn import enrollment, pending
from plane.utils.exception_logger import log_exception
from plane.authentication.utils.login import user_login
from plane.authentication.utils.password import is_password_strong
from plane.authentication.utils.host import base_host, user_ip
from plane.authentication.adapter.error import (
    AUTHENTICATION_ERROR_CODES,
    AuthenticationException,
)
from plane.utils.ip_address import get_client_ip
from plane.utils.path_validator import get_safe_redirect_url


class InstanceAdminEndpoint(BaseAPIView):
    permission_classes = [InstanceAdminPermission]

    @invalidate_cache(path="/api/instances/", user=False)
    # Create an instance admin
    def post(self, request):
        email = request.data.get("email", False)
        role = request.data.get("role", 20)

        if not email:
            return Response({"error": "Email is required"}, status=status.HTTP_400_BAD_REQUEST)

        instance = Instance.objects.first()
        if instance is None:
            return Response(
                {"error": "Instance is not registered yet"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Fetch the user
        user = User.objects.get(email=email)

        instance_admin = InstanceAdmin.objects.create(instance=instance, user=user, role=role)
        serializer = InstanceAdminSerializer(instance_admin)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @cache_response(60 * 60 * 2, user=False)
    def get(self, request):
        instance = Instance.objects.first()
        if instance is None:
            return Response(
                {"error": "Instance is not registered yet"},
                status=status.HTTP_403_FORBIDDEN,
            )
        instance_admins = InstanceAdmin.objects.filter(instance=instance)
        serializer = InstanceAdminSerializer(instance_admins, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @invalidate_cache(path="/api/instances/", user=False)
    def delete(self, request, pk):
        instance = Instance.objects.first()
        InstanceAdmin.objects.filter(instance=instance, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class InstanceAdminSignUpEndpoint(View):
    permission_classes = [AllowAny]

    @invalidate_cache(path="/api/instances/", user=False)
    def _throttled(self, request):
        """Refuse when this client is guessing too fast.

        The console carries instance-wide authority and a pinned domain does
        not cover it, because it checks the password directly instead of going
        through the provider adapters. That is deliberate — it is what keeps an
        administrator from pinning themselves out of the recovery path — so the
        password has to be rate limited here. This endpoint is a plain Django View, so the
        framework's default throttle does not apply and the limit has to be
        applied here, as the application sign-in routes already do.
        """
        # Fork (see FORK.md): and per submitted account, on God Mode's own
        # budget, so a client that varies its address still meets one.
        if admin_signin_throttles_allow(request, request.POST.get("email")):
            return None
        exc = AuthenticationException(
            error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
            error_message="RATE_LIMIT_EXCEEDED",
        )
        url = urljoin(base_host(request=request, is_admin=True), "?" + urlencode(exc.get_error_dict()))
        return HttpResponseRedirect(url)

    def post(self, request):
        throttled = self._throttled(request)
        if throttled is not None:
            return throttled

        # Check instance first (outside the transaction — no need to lock yet)
        instance = Instance.objects.first()
        if instance is None:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INSTANCE_NOT_CONFIGURED"],
                error_message="INSTANCE_NOT_CONFIGURED",
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Fast pre-check outside the lock (avoids contention when setup is
        # already done — the common path after first boot).
        # Use a global exists() check (not scoped to this instance row) so that
        # a stray second Instance row cannot bypass the guard (coderabbit).
        if instance.is_setup_done or InstanceAdmin.objects.exists():
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_ALREADY_EXIST"],
                error_message="ADMIN_ALREADY_EXIST",
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Get the email and password from all the user
        email = request.POST.get("email", False)
        password = request.POST.get("password", False)
        first_name = request.POST.get("first_name", False)
        last_name = request.POST.get("last_name", "")
        company_name = request.POST.get("company_name", "")
        # Telemetry is explicit opt-in. A missing or unexpected value fails closed.
        is_telemetry_enabled = request.POST.get("is_telemetry_enabled", "").lower() == "true"

        # return error if the email and password is not present
        if not email or not password or not first_name:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["REQUIRED_ADMIN_EMAIL_PASSWORD_FIRST_NAME"],
                error_message="REQUIRED_ADMIN_EMAIL_PASSWORD_FIRST_NAME",
                payload={
                    "email": email,
                    "first_name": first_name,
                    "last_name": last_name,
                    "company_name": company_name,
                    "is_telemetry_enabled": is_telemetry_enabled,
                },
            )
            url = urljoin(
                base_host(
                    request=request,
                    is_admin=True,
                ),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Validate the email
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INVALID_ADMIN_EMAIL"],
                error_message="INVALID_ADMIN_EMAIL",
                payload={
                    "email": email,
                    "first_name": first_name,
                    "last_name": last_name,
                    "company_name": company_name,
                    "is_telemetry_enabled": is_telemetry_enabled,
                },
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Check if already a user exists or not
        # Existing user
        if User.objects.filter(email=email).exists():
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_USER_ALREADY_EXIST"],
                error_message="ADMIN_USER_ALREADY_EXIST",
                payload={
                    "email": email,
                    "first_name": first_name,
                    "last_name": last_name,
                    "company_name": company_name,
                    "is_telemetry_enabled": is_telemetry_enabled,
                },
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)
        else:
            if not is_password_strong(password):
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["PASSWORD_TOO_WEAK"],
                    error_message="PASSWORD_TOO_WEAK",
                    payload={
                        "email": email,
                        "first_name": first_name,
                        "last_name": last_name,
                        "company_name": company_name,
                        "is_telemetry_enabled": is_telemetry_enabled,
                    },
                )
                url = urljoin(
                    base_host(request=request, is_admin=True),
                    "?" + urlencode(exc.get_error_dict()),
                )
                return HttpResponseRedirect(url)

            # Atomic check-and-create to eliminate the TOCTOU race
            # (GHSA-p548-28jp-wr4p).  Lock the Instance singleton row so that
            # two concurrent signup requests cannot both pass the "no admin yet"
            # check and then both create an InstanceAdmin.
            with transaction.atomic():
                # Re-acquire instance under a row-level lock.
                instance = Instance.objects.select_for_update().get(pk=instance.pk)

                # Re-check inside the lock — the pre-check above is racy; this
                # is the authoritative guard. Global exists() (not scoped to
                # this instance row) matches the pre-check (coderabbit).
                if instance.is_setup_done or InstanceAdmin.objects.exists():
                    exc = AuthenticationException(
                        error_code=AUTHENTICATION_ERROR_CODES["ADMIN_ALREADY_EXIST"],
                        error_message="ADMIN_ALREADY_EXIST",
                    )
                    url = urljoin(
                        base_host(request=request, is_admin=True),
                        "?" + urlencode(exc.get_error_dict()),
                    )
                    return HttpResponseRedirect(url)

                user = User.objects.create(
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    username=uuid.uuid4().hex,
                    password=make_password(password),
                    is_password_autoset=False,
                )
                _ = Profile.objects.create(user=user, company_name=company_name)
                # settings last active for the user
                user.is_active = True
                user.last_active = timezone.now()
                user.last_login_time = timezone.now()
                user.last_login_ip = get_client_ip(request=request)
                user.last_login_uagent = request.META.get("HTTP_USER_AGENT")
                user.token_updated_at = timezone.now()
                user.save()

                # Register the user as an instance admin
                _ = InstanceAdmin.objects.create(user=user, instance=instance)
                # Make the setup flag True
                instance.is_setup_done = True
                instance.instance_name = company_name
                instance.is_telemetry_enabled = is_telemetry_enabled
                instance.save()

            # Session writes stay outside the transaction — they must not be
            # held under the DB lock. Fork (see FORK.md): the very first
            # administrator enrolls a security key before the console opens.
            if settings.ADMIN_WEBAUTHN_REQUIRED:
                pending.start(request, user, pending.STAGE_ENROLL)
                url = urljoin(base_host(request=request, is_admin=True), "2fa/enroll/")
                return HttpResponseRedirect(url)

            user_login(request=request, user=user, is_admin=True)
            pending.mark_verified(request)
            url = urljoin(base_host(request=request, is_admin=True), "general/")
            return HttpResponseRedirect(url)


class InstanceAdminSignInEndpoint(View):
    permission_classes = [AllowAny]

    @invalidate_cache(path="/api/instances/", user=False)
    def _throttled(self, request):
        """Refuse when this client is guessing too fast.

        The console carries instance-wide authority and a pinned domain does
        not cover it, because it checks the password directly instead of going
        through the provider adapters. That is deliberate — it is what keeps an
        administrator from pinning themselves out of the recovery path — so the
        password has to be rate limited here. This endpoint is a plain Django View, so the
        framework's default throttle does not apply and the limit has to be
        applied here, as the application sign-in routes already do.
        """
        # Fork (see FORK.md): and per submitted account, on God Mode's own
        # budget, so a client that varies its address still meets one.
        if admin_signin_throttles_allow(request, request.POST.get("email")):
            return None
        exc = AuthenticationException(
            error_code=AUTHENTICATION_ERROR_CODES["RATE_LIMIT_EXCEEDED"],
            error_message="RATE_LIMIT_EXCEEDED",
        )
        url = urljoin(base_host(request=request, is_admin=True), "?" + urlencode(exc.get_error_dict()))
        return HttpResponseRedirect(url)

    def post(self, request):
        throttled = self._throttled(request)
        if throttled is not None:
            return throttled

        # Check instance first
        instance = Instance.objects.first()
        if instance is None:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INSTANCE_NOT_CONFIGURED"],
                error_message="INSTANCE_NOT_CONFIGURED",
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Get email and password
        email = request.POST.get("email", False)
        password = request.POST.get("password", False)

        # return error if the email and password is not present
        if not email or not password:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["REQUIRED_ADMIN_EMAIL_PASSWORD"],
                error_message="REQUIRED_ADMIN_EMAIL_PASSWORD",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Validate the email
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INVALID_ADMIN_EMAIL"],
                error_message="INVALID_ADMIN_EMAIL",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Fetch the user
        user = User.objects.filter(email=email).first()

        # Error out if the user is not present
        if not user:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_USER_DOES_NOT_EXIST"],
                error_message="ADMIN_USER_DOES_NOT_EXIST",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Reject bot service accounts (defense-in-depth for the same intent as
        # BOT_USER_LOGIN_FORBIDDEN on the app/space flow). Bots are internal
        # identities that act only via API tokens and must never sign in to the
        # admin console. A bot is never registered as an InstanceAdmin, so this
        # is not reachable today, but the guard closes the path regardless.
        # Reuse ADMIN_AUTHENTICATION_FAILED so no bot-specific admin error code
        # is disclosed to the caller.
        if user.is_bot:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_AUTHENTICATION_FAILED"],
                error_message="ADMIN_AUTHENTICATION_FAILED",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # is_active
        if not user.is_active:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_USER_DEACTIVATED"],
                error_message="ADMIN_USER_DEACTIVATED",
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Check password of the user
        if not user.check_password(password):
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_AUTHENTICATION_FAILED"],
                error_message="ADMIN_AUTHENTICATION_FAILED",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)

        # Check if the user is an instance admin
        if not InstanceAdmin.objects.filter(instance=instance, user=user):
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["ADMIN_AUTHENTICATION_FAILED"],
                error_message="ADMIN_AUTHENTICATION_FAILED",
                payload={"email": email},
            )
            url = urljoin(
                base_host(request=request, is_admin=True),
                "?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)
        # The password is proved; the session is not created yet. Fork (see
        # FORK.md): a second factor is required, so this step records a pending
        # state and stops. Nothing stamps last_login_* here either — a
        # half-finished sign-in is not a login; that happens on completion.
        if settings.ADMIN_WEBAUTHN_REQUIRED:
            credential_state = enrollment.state_for(user)
            # A disabled key still counts as enrolled. Sending this caller to
            # enrollment would let a password alone register a new key right
            # after the old one was flagged as cloned; only a shell reset
            # (enrollment.RESET_COMMAND) re-opens enrollment. Reached only
            # after the password and the admin check, so it tells nobody who
            # lacks the password anything. The account's own address rides
            # along so the console can print the exact reset command; the
            # caller has just proved the password for it.
            if credential_state == enrollment.LOCKED:
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["ADMIN_2FA_CREDENTIAL_DISABLED"],
                    error_message="ADMIN_2FA_CREDENTIAL_DISABLED",
                    payload={"email": user.email},
                )
                url = urljoin(
                    base_host(request=request, is_admin=True),
                    "?" + urlencode(exc.get_error_dict()),
                )
                return HttpResponseRedirect(url)
            has_credential = credential_state == enrollment.ACTIVE
            stage = pending.STAGE_ASSERT if has_credential else pending.STAGE_ENROLL
            pending.start(request, user, stage)
            url = urljoin(
                base_host(request=request, is_admin=True),
                "2fa/" if has_credential else "2fa/enroll/",
            )
            return HttpResponseRedirect(url)

        # settings last active for the user
        user.is_active = True
        user.last_active = timezone.now()
        user.last_login_time = timezone.now()
        user.last_login_ip = get_client_ip(request=request)
        user.last_login_uagent = request.META.get("HTTP_USER_AGENT")
        user.token_updated_at = timezone.now()
        user.save()

        # get tokens for user
        user_login(request=request, user=user, is_admin=True)
        pending.mark_verified(request)
        url = urljoin(base_host(request=request, is_admin=True), "general/")
        return HttpResponseRedirect(url)


class InstanceAdminUserMeEndpoint(BaseAPIView):
    permission_classes = [InstanceAdminPermission]

    def get(self, request):
        serializer = InstanceAdminMeSerializer(request.user)
        return Response(serializer.data, status=status.HTTP_200_OK)


class InstanceAdminUserSessionEndpoint(BaseAPIView):
    permission_classes = [AllowAny]

    def get(self, request):
        if request.user.is_authenticated and InstanceAdmin.objects.filter(user=request.user).exists():
            serializer = InstanceAdminMeSerializer(request.user)
            data = {"is_authenticated": True}
            data["user"] = serializer.data
            return Response(data, status=status.HTTP_200_OK)

        # Fork (see FORK.md): a caller who proved a password but not a second
        # factor is not authenticated, yet the console still has to know which
        # step to render. The email is echoed from the caller's own session, so
        # this discloses nothing they did not just supply.
        blob = pending.peek(request)
        if blob:
            return Response(
                {
                    "is_authenticated": False,
                    "is_2fa_pending": True,
                    "requires_enrollment": blob.get("stage") == pending.STAGE_ENROLL,
                    "email": blob.get("email", ""),
                },
                status=status.HTTP_200_OK,
            )
        return Response({"is_authenticated": False}, status=status.HTTP_200_OK)


class InstanceAdminSignOutEndpoint(View):
    permission_classes = [InstanceAdminPermission]

    def post(self, request):
        # Stamp the logout only when there is a user to stamp it on. A caller
        # in the pending second-factor state is anonymous, and the lookup used
        # to raise before logout() ran — leaving the pending blob, and its
        # accumulated attempt count, in place after "Start over".
        try:
            if request.user.is_authenticated:
                user = User.objects.get(pk=request.user.id)
                user.last_logout_ip = user_ip(request=request)
                user.last_logout_time = timezone.now()
                user.save()
        except Exception as error:
            log_exception(error)

        # flush() rather than logout(): it clears the session for an anonymous
        # caller too, which is the whole point here.
        request.session.flush()
        url = get_safe_redirect_url(base_url=base_host(request=request, is_admin=True), next_path="")
        return HttpResponseRedirect(url)
