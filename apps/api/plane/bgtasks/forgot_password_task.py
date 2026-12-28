# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import logging
import uuid
from datetime import timedelta

# Third party imports
from celery import shared_task
from django.db import OperationalError

# Django imports
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils.encoding import smart_str
from django.utils.http import urlsafe_base64_decode

# Module imports
from plane.authentication.account_throttle import normalise_identifier
from plane.authentication.utils.password_reset import (
    RESET_SURFACES,
    is_reset_surface,
    generate_password_token,
    may_reset_password,
    reset_link,
    reset_site,
)
from plane.db.models import User
from plane.mailer.exceptions import MailerError, MailRetryableError
from plane.mailer.retry import code_store, log_outdated_mail, retry_account_mail, wait_for_mail_server
from plane.mailer.service import enqueue_rendered_email
from plane.mailer.tokens import email_idempotency_token
from plane.utils.email import generate_plain_text_from_html

# Fork (see FORK.md): failures are logged by exception type only. A mail error
# can carry the recipient address in its text (an SMTP refusal names it), and
# the reset path never writes an address to the log.
logger = logging.getLogger("plane.exception")

# Fork (see FORK.md): the release that deletes the compatibility task below.
LEGACY_FORGOT_PASSWORD_TASK_REMOVED_IN = "0.10.0"


def _send_reset_link(user, uidb64, token, site, idempotency_key):
    abs_url = reset_link(site, uidb64, token, user.email)

    context = {
        "first_name": user.first_name,
        "forgot_password_url": abs_url,
        "email": user.email,
    }

    html_content = render_to_string("emails/auth/forgot_password.html", context)

    text_content = generate_plain_text_from_html(html_content)

    enqueue_rendered_email(
        recipient_email=user.email,
        recipient_user=user,
        template_key="auth.forgot_password",
        subject="Reset your Hangar password",
        text_body=text_content,
        html_body=html_content,
        expires_in=timedelta(hours=1),
        idempotency_key=f"forgot-password:{idempotency_key}",
    )


def _log_failure(error):
    logger.error("Password reset email failed: %s", type(error).__name__)


def log_reset_enqueue_failure(error):
    """The forgotten-password request could not enqueue its task (broker down)."""
    logger.error("Password reset task could not be queued: %s", type(error).__name__)


@shared_task(bind=True, autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def send_password_reset_email(self, email, surface):
    """Fork (see FORK.md): the whole forgotten-password decision, off the request.

    The request enqueues this for every valid email it accepts, with the
    normalised email and the surface (``app`` or ``space``) and nothing about an
    account, so its work and its answer do not depend on whether an account
    exists. Looking the account up, deciding whether it gets a link, minting the
    token and rendering the mail all happen here. The link's base URL comes
    from settings; a message naming any other surface is dropped.

    The mail's idempotency key is bound to this task's id and the account, so
    a retry of one request (the token differs each time) sends one mail.

    When the mail server could not be reached, a later attempt sends a new link
    only if one from the first attempt would still work: not after the password
    or the address changed.
    """
    try:
        if not is_reset_surface(surface):
            logger.error("Password reset task dropped: surface not recognised")
            return
        site = reset_site(surface)
        if site is None:
            logger.error("Password reset task dropped: base URL not configured for the surface")
            return
        email = normalise_identifier(email)
        if not email:
            return
        user = User.objects.filter(email=email).first()
        if not may_reset_password(user):
            return
        request_id = self.request.id or uuid.uuid4().hex
        # What a reset token is bound to (PasswordResetTokenGenerator), as an opaque digest.
        state = email_idempotency_token("password-reset-state", user.id, user.password, user.last_login, user.email)
        state_key = f"password_reset_mail:{request_id}"
        if self.request.retries:
            # Nothing is stored when the earlier attempt failed before it could send.
            if code_store(cache.get, state_key) not in (None, state):
                log_outdated_mail(self)
                return
        wait_for_mail_server(self)
        uidb64, token = generate_password_token(user)
        try:
            _send_reset_link(
                user,
                uidb64,
                token,
                site,
                email_idempotency_token("forgot-password", "task", request_id, user.id),
            )
        except MailRetryableError:
            code_store(cache.add, state_key, state, timeout=settings.PASSWORD_RESET_TIMEOUT)
            raise
    except MailerError as e:
        retry_account_mail(self, e)
    except Exception as e:
        _log_failure(e)
        if isinstance(e, OperationalError):
            raise


def _legacy_user(uidb64, email):
    try:
        user = User.objects.filter(id=smart_str(urlsafe_base64_decode(uidb64))).first()
    except (ValueError, TypeError, OverflowError, ValidationError):
        return None
    if user is None or normalise_identifier(user.email) != normalise_identifier(email):
        return None
    return user


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def forgot_password(first_name, email, uidb64, token, current_site):
    """Deliver a reset link minted before an upgrade.

    Fork (see FORK.md): compatibility only, removed in 0.10.0
    (``LEGACY_FORGOT_PASSWORD_TASK_REMOVED_IN``). Nothing enqueues it any more;
    it stays registered so messages already in the broker when a release with
    ``send_password_reset_email`` is deployed are still delivered. The message
    does not choose the link base: ``current_site`` only selects one of the
    configured surfaces, and any other value drops the message. The account is
    resolved from the link and must still be allowed to reset its password.
    """
    try:
        sites = [reset_site(surface) for surface in RESET_SURFACES]
        site = next((site for site in sites if site is not None and site == str(current_site)), None)
        if site is None:
            # Either no surface has a configured base URL, or the message names
            # a base no surface is configured with.
            reason = "base URL not configured" if all(s is None for s in sites) else "surface not recognised"
            logger.error("Password reset task dropped: %s", reason)
            return
        user = _legacy_user(uidb64, email)
        if not may_reset_password(user):
            return
        if not PasswordResetTokenGenerator().check_token(user, token):
            log_outdated_mail(forgot_password)
            return
        wait_for_mail_server(forgot_password)
        _send_reset_link(
            user,
            uidb64,
            token,
            site,
            email_idempotency_token("forgot-password", uidb64, token),
        )
    except MailerError as e:
        retry_account_mail(forgot_password, e)
    except Exception as e:
        _log_failure(e)
        if isinstance(e, OperationalError):
            raise
