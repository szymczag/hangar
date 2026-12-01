# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import logging
from datetime import timedelta

# Third party imports
from celery import shared_task
from django.db import OperationalError

# Django imports
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.template.loader import render_to_string
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode

# Module imports
from plane.authentication.account_throttle import normalise_identifier
from plane.authentication.utils.federated_password import is_password_managed_by_provider
from plane.db.models import User
from plane.mailer.service import enqueue_rendered_email
from plane.mailer.tokens import email_idempotency_token
from plane.utils.email import generate_plain_text_from_html

# Fork (see FORK.md): failures are logged by exception type only. A mail error
# can carry the recipient address in its text (an SMTP refusal names it), and
# the reset path never writes an address to the log.
logger = logging.getLogger("plane.exception")


def generate_password_token(user):
    uidb64 = urlsafe_base64_encode(smart_bytes(user.id))
    token = PasswordResetTokenGenerator().make_token(user)

    return uidb64, token


def may_receive_reset_email(user):
    """Fork (see FORK.md): whether a forgotten-password request mails this account.

    No mail for an account that does not exist, is deactivated, is a service
    account (bot), or is bound to an identity provider (it has no Hangar
    password to reset). An account whose password was set automatically but
    that is not federated -- one that signs in with magic codes -- still gets a
    link: that is how it chooses a password.
    """
    return user is not None and user.is_active and not user.is_bot and not is_password_managed_by_provider(user)


def _send_reset_link(first_name, email, uidb64, token, current_site):
    relative_link = f"/accounts/reset-password/?uidb64={uidb64}&token={token}&email={email}"
    abs_url = str(current_site) + relative_link

    subject = "Reset your Hangar password"

    context = {
        "first_name": first_name,
        "forgot_password_url": abs_url,
        "email": email,
    }

    html_content = render_to_string("emails/auth/forgot_password.html", context)

    text_content = generate_plain_text_from_html(html_content)

    recipient = User.objects.filter(email__iexact=email).first()
    enqueue_rendered_email(
        recipient_email=email,
        recipient_user=recipient,
        template_key="auth.forgot_password",
        subject=subject,
        text_body=text_content,
        html_body=html_content,
        expires_in=timedelta(hours=1),
        idempotency_key=f"forgot-password:{email_idempotency_token('forgot-password', uidb64, token)}",
    )


def _log_failure(error):
    logger.error("Password reset email failed: %s", type(error).__name__)


def log_reset_enqueue_failure(error):
    """The forgotten-password request could not enqueue its task (broker down)."""
    logger.error("Password reset task could not be queued: %s", type(error).__name__)


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def send_password_reset_email(email, current_site):
    """Fork (see FORK.md): the whole forgotten-password decision, off the request.

    The request enqueues this for every valid email it accepts, with the
    normalised email and the surface's base URL and nothing about an account,
    so its work and its answer do not depend on whether an account exists.
    Looking the account up, deciding whether it gets a link, minting the token
    and rendering the mail all happen here.
    """
    try:
        email = normalise_identifier(email)
        if not email:
            return
        user = User.objects.filter(email=email).first()
        if not may_receive_reset_email(user):
            return
        uidb64, token = generate_password_token(user)
        _send_reset_link(user.first_name, user.email, uidb64, token, current_site)
    except Exception as e:
        _log_failure(e)
        if isinstance(e, OperationalError):
            raise


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def forgot_password(first_name, email, uidb64, token, current_site):
    """Deliver a reset link minted before an upgrade.

    Fork (see FORK.md): nothing enqueues this any more; it stays registered so
    messages already in the broker when a release with
    ``send_password_reset_email`` is deployed are still delivered.
    """
    try:
        _send_reset_link(first_name, email, uidb64, token, current_site)
    except Exception as e:
        _log_failure(e)
        if isinstance(e, OperationalError):
            raise
