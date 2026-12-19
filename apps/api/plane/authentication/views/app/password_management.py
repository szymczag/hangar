# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import os
from urllib.parse import urlencode, urljoin

# Third party imports
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

# Django imports
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponseRedirect
from django.utils.encoding import DjangoUnicodeDecodeError, smart_str
from django.utils.http import urlsafe_base64_decode
from django.views import View

# Module imports
from plane.bgtasks.forgot_password_task import log_reset_enqueue_failure, send_password_reset_email
from plane.license.models import Instance
from plane.db.models import User
from plane.license.utils.instance_value import get_configuration_value
from plane.mailer.configuration import is_email_delivery_configured
from plane.authentication.utils.host import base_host
from plane.authentication.utils.account_claim import prove_mailbox
from plane.authentication.utils.password import is_password_strong
from plane.authentication.adapter.error import (
    AuthenticationException,
    AUTHENTICATION_ERROR_CODES,
)
from plane.authentication import account_throttle
from plane.authentication.rate_limit import (
    AuthenticationThrottle,
    throttle_account_budget,
    throttle_reset_redirect,
)
from plane.authentication.utils.password_reset import may_reset_password


def _user_from_uid(uidb64):
    """Fork (see FORK.md): the account a reset link names, or None.

    Every uid that does not name an account -- not base64, not UTF-8, not a
    UUID, or no such user -- gets the same answer as a bad token.
    """
    try:
        return User.objects.filter(id=smart_str(urlsafe_base64_decode(uidb64))).first()
    except (ValueError, TypeError, OverflowError, ValidationError):
        return None


class ForgotPasswordEndpoint(APIView):
    permission_classes = [AllowAny]

    throttle_classes = [AuthenticationThrottle]

    # Fork (see FORK.md): per address (above), then per submitted email, before
    # anything else; a known and an unknown email spend and are refused alike.
    @throttle_account_budget("reset")
    def post(self, request):
        # Fork (see FORK.md): compared as sign-in compares it.
        email = account_throttle.normalise_identifier(request.data.get("email"))

        # Check instance configuration
        instance = Instance.objects.first()
        if instance is None or not instance.is_setup_done:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INSTANCE_NOT_CONFIGURED"],
                error_message="INSTANCE_NOT_CONFIGURED",
            )
            return Response(exc.get_error_dict(), status=status.HTTP_400_BAD_REQUEST)

        (EMAIL_HOST,) = get_configuration_value([{"key": "EMAIL_HOST", "default": os.environ.get("EMAIL_HOST")}])

        if not is_email_delivery_configured(EMAIL_HOST):
            exc = AuthenticationException(
                error_message="SMTP_NOT_CONFIGURED",
                error_code=AUTHENTICATION_ERROR_CODES["SMTP_NOT_CONFIGURED"],
            )
            return Response(exc.get_error_dict(), status=status.HTTP_400_BAD_REQUEST)

        try:
            validate_email(email)
        except ValidationError:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["INVALID_EMAIL"],
                error_message="INVALID_EMAIL",
            )
            return Response(exc.get_error_dict(), status=status.HTTP_400_BAD_REQUEST)

        # Fork (see FORK.md): the request does the same work for every valid
        # email. It never looks the account up: it enqueues one task with the
        # normalised email and the surface, and the task decides whether a link
        # is sent. If the broker refuses the task, the failure is logged without
        # the email and the answer is unchanged, so it cannot depend on the
        # account either.
        try:
            send_password_reset_email.delay(email, "app")
        except Exception as e:
            log_reset_enqueue_failure(e)
        return Response(
            {"message": "Check your email to reset your password"},
            status=status.HTTP_200_OK,
        )


class ResetPasswordEndpoint(View):
    # Fork (see FORK.md): per address, before the link is decoded or checked.
    @throttle_reset_redirect(is_app=True)
    def post(self, request, uidb64, token):
        try:
            # Decode the id from the uidb64
            user = _user_from_uid(uidb64)
            if user is None:
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["INVALID_PASSWORD_TOKEN"],
                    error_message="INVALID_PASSWORD_TOKEN",
                )
                params = exc.get_error_dict()
                url = urljoin(
                    base_host(request=request, is_app=True),
                    "accounts/reset-password?" + urlencode(params),
                )
                return HttpResponseRedirect(url)

            # Fork (see FORK.md): the token first, then whether the account may
            # reset its password at all, with one answer for both. An account
            # that may not be sent a link (deactivated, service, federated) may
            # not use one either, and gets the same answer as a bad link. Both
            # checks run for every account the uid names.
            token_valid = PasswordResetTokenGenerator().check_token(user, token)
            eligible = may_reset_password(user)
            if not (token_valid and eligible):
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["INVALID_PASSWORD_TOKEN"],
                    error_message="INVALID_PASSWORD_TOKEN",
                )
                params = exc.get_error_dict()
                url = urljoin(
                    base_host(request=request, is_app=True),
                    "accounts/reset-password?" + urlencode(params),
                )
                return HttpResponseRedirect(url)

            password = request.POST.get("password", False)

            if not password:
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["INVALID_PASSWORD"],
                    error_message="INVALID_PASSWORD",
                )
                url = urljoin(
                    base_host(request=request, is_app=True),
                    "accounts/reset-password?" + urlencode(exc.get_error_dict()),
                )
                return HttpResponseRedirect(url)

            # Check the password complexity
            if not is_password_strong(password):
                exc = AuthenticationException(
                    error_code=AUTHENTICATION_ERROR_CODES["PASSWORD_TOO_WEAK"],
                    error_message="PASSWORD_TOO_WEAK",
                )
                url = urljoin(
                    base_host(request=request, is_app=True),
                    "accounts/reset-password?" + urlencode(exc.get_error_dict()),
                )
                return HttpResponseRedirect(url)

            # set_password also hashes the password that the user will get
            user.set_password(password)
            user.is_password_autoset = False
            # Saved before ending access, so the old password cannot open a
            # session that outlives it.
            user.save()
            # The reset link is only mailed to the account's address: a first
            # proof ends the sessions and API tokens that came before it.
            prove_mailbox(user, rotate_password=False)

            url = urljoin(
                base_host(request=request, is_app=True),
                "sign-in?" + urlencode({"success": True}),
            )
            return HttpResponseRedirect(url)
        except DjangoUnicodeDecodeError:
            exc = AuthenticationException(
                error_code=AUTHENTICATION_ERROR_CODES["EXPIRED_PASSWORD_TOKEN"],
                error_message="EXPIRED_PASSWORD_TOKEN",
            )
            url = urljoin(
                base_host(request=request, is_app=True),
                "accounts/reset-password?" + urlencode(exc.get_error_dict()),
            )
            return HttpResponseRedirect(url)
