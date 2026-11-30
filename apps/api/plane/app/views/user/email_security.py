# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Self-service OpenPGP key lifecycle endpoints."""

import logging
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from plane.app.serializers.email_security import (
    OpenPGPChallengeVerifySerializer,
    OpenPGPKeyRemovalSerializer,
    OpenPGPKeySerializer,
    OpenPGPKeyUploadSerializer,
)
from plane.app.views.base import BaseAPIView
from plane.authentication.rate_limit import throttle_session_password
from plane.db.models import EmailOutbox, EmailSuppression, OpenPGPKeyChallenge, User, UserOpenPGPKey
from plane.ext.models import UserOpenPGPPolicy
from plane.mailer.audit import email_receipt
from plane.mailer.enums import OpenPGPKeyStatus, OutboxStatus
from plane.mailer.exceptions import MailerError, OpenPGPError
from plane.mailer.openpgp import inspect_certificate
from plane.mailer.service import enqueue_rendered_email

logger = logging.getLogger("plane.api")
REAUTHENTICATION_WINDOW = timedelta(minutes=15)
CHALLENGE_LIFETIME = timedelta(minutes=15)
MAX_CHALLENGE_ATTEMPTS = 5
CHALLENGE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
PUBLIC_CERTIFICATE_ERROR = (
    "The public certificate could not be accepted. Verify that it is a valid ASCII-armored OpenPGP public "
    "certificate with a supported encryption key."
)


class OpenPGPUploadThrottle(UserRateThrottle):
    rate = "5/hour"
    scope = "openpgp_upload"


class OpenPGPChallengeThrottle(UserRateThrottle):
    rate = "5/hour"
    scope = "openpgp_challenge"


class OpenPGPVerifyThrottle(UserRateThrottle):
    rate = "20/hour"
    scope = "openpgp_verify"


class OpenPGPTestThrottle(UserRateThrottle):
    rate = "3/hour"
    scope = "openpgp_test"


def _self_service_allowed(user):
    """Refuse when an administrator manages this account's key.

    The lock lives on the account rather than on a key: attached to a key it
    would be escaped by enrolling another one, which is the thing it exists to
    prevent.
    """
    policy = UserOpenPGPPolicy.objects.filter(user=user).first()
    if policy is not None and policy.is_locked:
        return Response(
            {
                "error": (
                    "An instance administrator manages the encryption key for this account. Ask them to change it."
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _verification_possible():
    """Verifying a key means receiving a code that only its holder can read.

    The mailer encrypts a challenge whenever one names a key, regardless of
    whether the instance has switched encryption on — but it refuses outright
    without durable delivery, because that path cannot encrypt at all. Saying so
    here beats surfacing the enqueue failure as an opaque 503.
    """
    if not settings.EMAIL_DELIVERY_V2_ENABLED:
        return Response(
            {
                "error": (
                    "Verifying a key needs durable email delivery, which this instance "
                    "has not enabled. The key stays enrolled until then."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )
    return None


def _delivery_required():
    """Guards the operations that would actually send an encrypted message.

    Enrolling a key is deliberately not one of them. Gating enrolment on the
    feature made preparing for it impossible: nobody could hold a verified key
    until an administrator switched encryption on, and the moment they did,
    every message went out in the clear until people got organised. Keys can
    now be enrolled and verified beforehand and start being used the moment
    the instance enables delivery.
    """
    if not settings.EMAIL_OPENPGP_ENABLED:
        return Response(
            {"error": "OpenPGP email security is not enabled for this instance."},
            status=status.HTTP_409_CONFLICT,
        )
    return None


def _require_recent_authentication(request, password: str = "") -> Response | None:
    user = request.user
    if not user.is_password_autoset:
        if not password or not user.check_password(password):
            return Response(
                {"error": "Your current password is required."},
                status=status.HTTP_403_FORBIDDEN,
            )
        request.session["reauthenticated_at"] = timezone.now().isoformat()
        request.session.save()
        return None

    raw_timestamp = request.session.get("reauthenticated_at")
    parsed = parse_datetime(raw_timestamp) if isinstance(raw_timestamp, str) else None
    if parsed is None or timezone.now() - parsed > REAUTHENTICATION_WINDOW:
        return Response(
            {"error": "Sign in again before changing your email encryption key."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _send_key_changed_alert(user, action: str, key_id: uuid.UUID) -> None:
    try:
        enqueue_rendered_email(
            recipient_email=user.email,
            recipient_user=user,
            template_key="security.openpgp_changed",
            subject="Hangar email security changed",
            text_body=f"Your OpenPGP email key was {action}. If you did not do this, secure your account now.",
            html_body=(
                f"<p>Your OpenPGP email key was <strong>{action}</strong>.</p>"
                "<p>If you did not do this, secure your account now.</p>"
            ),
            idempotency_key=f"openpgp-key-changed:{key_id}:{action}",
            expires_in=timedelta(hours=24),
        )
    except MailerError:
        logger.exception("Could not enqueue OpenPGP key-change alert", extra={"key_id": str(key_id)})


class EmailSecurityStatusEndpoint(BaseAPIView):
    def get(self, request):
        UserOpenPGPKey.objects.filter(
            user=request.user,
            status__in=[OpenPGPKeyStatus.ACTIVE, OpenPGPKeyStatus.PENDING, OpenPGPKeyStatus.REPLACED],
            key_expires_at__isnull=False,
            key_expires_at__lte=timezone.now(),
        ).update(status=OpenPGPKeyStatus.EXPIRED, updated_at=timezone.now())
        keys = UserOpenPGPKey.objects.filter(user=request.user, status__in=["active", "pending"]).order_by("-version")
        active = next((key for key in keys if key.status == OpenPGPKeyStatus.ACTIVE), None)
        pending = next((key for key in keys if key.status == OpenPGPKeyStatus.PENDING), None)
        recipient_email = request.user.email.strip().lower()
        suppressions = list(
            EmailSuppression.objects.filter(email_address=recipient_email, is_active=True).values_list(
                "reason", flat=True
            )
        )
        return Response(
            {
                "enabled": settings.EMAIL_OPENPGP_ENABLED,
                "notification_mode": "encrypted" if active else "in_app_only",
                "active_key": OpenPGPKeySerializer(active).data if active else None,
                "pending_key": OpenPGPKeySerializer(pending).data if pending else None,
                "account_mail_encrypted": False,
                "active_suppressions": suppressions,
            },
            status=status.HTTP_200_OK,
        )


class EmailSecurityReceiptEndpoint(BaseAPIView):
    def get(self, request):
        recipient_email = request.user.email.strip().lower()
        queryset = EmailOutbox.objects.filter(Q(recipient=request.user) | Q(recipient_email=recipient_email))
        receipt_code = request.query_params.get("receipt", "").strip().upper()
        if receipt_code:
            queryset = queryset.filter(receipt_code=receipt_code)
        queryset = queryset.order_by("-created_at")[:100]
        return Response(
            {"results": [email_receipt(outbox) for outbox in queryset]},
            status=status.HTTP_200_OK,
        )


class EmailSecurityKeyUploadEndpoint(BaseAPIView):
    throttle_classes = [OpenPGPUploadThrottle]

    # Fork (see FORK.md): a submitted current password spends the account's budget.
    @throttle_session_password("password")
    def post(self, request):
        serializer = OpenPGPKeyUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reauth_error = _require_recent_authentication(request, serializer.validated_data.get("password", ""))
        if reauth_error:
            return reauth_error

        managed = _self_service_allowed(request.user)
        if managed:
            return managed
        try:
            info = inspect_certificate(serializer.validated_data["certificate"])
        except OpenPGPError:
            return Response({"error": PUBLIC_CERTIFICATE_ERROR}, status=status.HTTP_400_BAD_REQUEST)

        key_id = uuid.uuid4()
        now = timezone.now()
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            existing = UserOpenPGPKey.objects.select_for_update().filter(user=request.user)
            if existing.filter(
                primary_fingerprint=info.primary_fingerprint,
                status__in=[OpenPGPKeyStatus.ACTIVE, OpenPGPKeyStatus.PENDING],
            ).exists():
                return Response(
                    {"error": "This public certificate is already configured."},
                    status=status.HTTP_409_CONFLICT,
                )
            existing.filter(status=OpenPGPKeyStatus.PENDING).update(
                status=OpenPGPKeyStatus.INVALID,
                updated_at=now,
            )
            next_version = (existing.aggregate(value=Max("version"))["value"] or 0) + 1
            key = UserOpenPGPKey.objects.create(
                id=key_id,
                user=request.user,
                version=next_version,
                certificate=info.normalized_certificate,
                primary_fingerprint=info.primary_fingerprint,
                encryption_subkey_fingerprint=info.encryption_subkey_fingerprint,
                primary_algorithm=info.primary_algorithm,
                encryption_algorithm=info.encryption_algorithm,
                encryption_key_size=info.encryption_key_size,
                key_created_at=info.created_at,
                key_expires_at=info.expires_at,
                last_validated_at=now,
                status=OpenPGPKeyStatus.PENDING,
            )
        return Response(OpenPGPKeySerializer(key).data, status=status.HTTP_201_CREATED)


class EmailSecurityChallengeEndpoint(BaseAPIView):
    throttle_classes = [OpenPGPChallengeThrottle]

    def post(self, request, key_id):
        unavailable = _verification_possible()
        if unavailable:
            return unavailable

        key = (
            UserOpenPGPKey.objects.filter(
                pk=key_id,
                user=request.user,
                status=OpenPGPKeyStatus.PENDING,
            )
            .filter(Q(key_expires_at__isnull=True) | Q(key_expires_at__gt=timezone.now()))
            .first()
        )
        if key is None:
            return Response({"error": "Pending key not found."}, status=status.HTTP_404_NOT_FOUND)

        now = timezone.now()
        challenge_id = uuid.uuid4()
        code = "".join(secrets.choice(CHALLENGE_ALPHABET) for _ in range(16))
        with transaction.atomic():
            OpenPGPKeyChallenge.objects.filter(key=key, consumed_at__isnull=True).update(consumed_at=now)
            challenge = OpenPGPKeyChallenge.objects.create(
                id=challenge_id,
                key=key,
                token_digest=make_password(code),
                expires_at=now + CHALLENGE_LIFETIME,
            )
        try:
            result = enqueue_rendered_email(
                recipient_email=request.user.email,
                recipient_user=request.user,
                template_key="security.openpgp_challenge",
                subject="Verify your Hangar OpenPGP key",
                text_body=f"Enter this verification code in Hangar: {code}",
                html_body=f"<p>Enter this verification code in Hangar:</p><p><strong>{code}</strong></p>",
                idempotency_key=f"openpgp-challenge:{challenge.id}",
                expires_in=CHALLENGE_LIFETIME,
                encryption_key=key,
            )
        except MailerError:
            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=("consumed_at", "updated_at"))
            return Response(
                {"error": "The encrypted verification message could not be queued."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if result.status not in {
            OutboxStatus.QUEUED,
            OutboxStatus.PROCESSING,
            OutboxStatus.ACCEPTED,
            OutboxStatus.ACCEPTANCE_UNKNOWN,
            OutboxStatus.DELIVERED,
        }:
            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=("consumed_at", "updated_at"))
            return Response(
                {"error": "Email delivery is suppressed for this address."},
                status=status.HTTP_409_CONFLICT,
            )
        challenge.sent_at = timezone.now()
        challenge.save(update_fields=("sent_at", "updated_at"))
        return Response(
            {"challenge_id": challenge.id, "expires_at": challenge.expires_at},
            status=status.HTTP_202_ACCEPTED,
        )


class EmailSecurityChallengeVerifyEndpoint(BaseAPIView):
    throttle_classes = [OpenPGPVerifyThrottle]

    def post(self, request, key_id):
        serializer = OpenPGPChallengeVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        now = timezone.now()
        with transaction.atomic():
            challenge = (
                OpenPGPKeyChallenge.objects.select_for_update()
                .select_related("key")
                .filter(
                    key_id=key_id,
                    key__user=request.user,
                    key__status=OpenPGPKeyStatus.PENDING,
                    consumed_at__isnull=True,
                    expires_at__gt=now,
                )
                .order_by("-created_at")
                .first()
            )
            if challenge is None:
                return Response(
                    {"error": "The verification challenge is missing or expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not check_password(serializer.validated_data["code"].upper(), challenge.token_digest):
                challenge.attempts += 1
                if challenge.attempts >= MAX_CHALLENGE_ATTEMPTS:
                    challenge.consumed_at = now
                challenge.save(update_fields=("attempts", "consumed_at", "updated_at"))
                return Response({"error": "The verification code is invalid."}, status=status.HTTP_400_BAD_REQUEST)

            key = UserOpenPGPKey.objects.select_for_update().get(pk=key_id, user=request.user)
            if key.key_expires_at is not None and key.key_expires_at <= now:
                key.status = OpenPGPKeyStatus.EXPIRED
                key.save(update_fields=("status", "updated_at"))
                challenge.consumed_at = now
                challenge.save(update_fields=("consumed_at", "updated_at"))
                return Response(
                    {"error": "The OpenPGP key expired before verification."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            UserOpenPGPKey.objects.filter(user=request.user, status=OpenPGPKeyStatus.ACTIVE).update(
                status=OpenPGPKeyStatus.REPLACED,
                replaced_at=now,
                updated_at=now,
            )
            key.status = OpenPGPKeyStatus.ACTIVE
            key.verified_at = now
            key.last_validated_at = now
            key.save(update_fields=("status", "verified_at", "last_validated_at", "updated_at"))
            challenge.consumed_at = now
            challenge.save(update_fields=("consumed_at", "updated_at"))

        _send_key_changed_alert(request.user, "activated", key.id)
        return Response(OpenPGPKeySerializer(key).data, status=status.HTTP_200_OK)


class EmailSecurityKeyEndpoint(BaseAPIView):
    # Fork (see FORK.md): a submitted current password spends the account's budget.
    @throttle_session_password("password")
    def delete(self, request, key_id):
        serializer = OpenPGPKeyRemovalSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        reauth_error = _require_recent_authentication(request, serializer.validated_data.get("password", ""))
        if reauth_error:
            return reauth_error

        managed = _self_service_allowed(request.user)
        if managed:
            return managed
        now = timezone.now()
        with transaction.atomic():
            key = (
                UserOpenPGPKey.objects.select_for_update()
                .filter(
                    pk=key_id,
                    user=request.user,
                    status__in=[OpenPGPKeyStatus.ACTIVE, OpenPGPKeyStatus.PENDING],
                )
                .first()
            )
            if key is None:
                return Response({"error": "Key not found."}, status=status.HTTP_404_NOT_FOUND)
            key.status = OpenPGPKeyStatus.REVOKED
            key.revoked_at = now
            key.save(update_fields=("status", "revoked_at", "updated_at"))
            OpenPGPKeyChallenge.objects.filter(key=key, consumed_at__isnull=True).update(consumed_at=now)
        _send_key_changed_alert(request.user, "removed", key.id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class EmailSecurityTestEndpoint(BaseAPIView):
    throttle_classes = [OpenPGPTestThrottle]

    def post(self, request, key_id):
        disabled = _delivery_required()
        if disabled:
            return disabled
        key = (
            UserOpenPGPKey.objects.filter(
                pk=key_id,
                user=request.user,
                status=OpenPGPKeyStatus.ACTIVE,
            )
            .filter(Q(key_expires_at__isnull=True) | Q(key_expires_at__gt=timezone.now()))
            .first()
        )
        if key is None:
            return Response({"error": "Active key not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            result = enqueue_rendered_email(
                recipient_email=request.user.email,
                recipient_user=request.user,
                template_key="security.openpgp_test",
                subject="Hangar encrypted email test",
                text_body="Your Hangar OpenPGP email configuration works.",
                html_body="<p>Your Hangar OpenPGP email configuration works.</p>",
                idempotency_key=f"openpgp-test:{key.id}:{timezone.now().strftime('%Y%m%d%H')}",
                expires_in=timedelta(hours=1),
                encryption_key=key,
            )
        except MailerError:
            return Response(
                {"error": "The encrypted test message could not be queued."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if result.status not in {
            OutboxStatus.QUEUED,
            OutboxStatus.PROCESSING,
            OutboxStatus.ACCEPTED,
            OutboxStatus.ACCEPTANCE_UNKNOWN,
            OutboxStatus.DELIVERED,
        }:
            return Response(
                {"error": "Email delivery is suppressed for this address."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({"status": result.status, "outbox_id": result.outbox_id}, status=status.HTTP_202_ACCEPTED)
