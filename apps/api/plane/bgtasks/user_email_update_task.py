# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json
from datetime import timedelta

# Third party imports
from celery import shared_task
from django.db import OperationalError

# Django imports
from django.core.cache import cache
from django.template.loader import render_to_string
from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import RedisError

# Module imports
from plane.db.models import User
from plane.mailer.exceptions import MailerError
from plane.mailer.retry import (
    LONG_RETRY_DELAYS,
    code_store,
    log_outdated_mail,
    retry_account_mail,
    wait_for_mail_server,
)
from plane.mailer.service import enqueue_rendered_email
from plane.mailer.tokens import email_idempotency_token
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception


def email_update_code_pointer(email, token):
    """Cache key under which the API notes where it keeps this code.

    Fork (see FORK.md): that place depends on the user, whom the task's message
    does not name. The key holds neither the address nor the code.
    """
    return f"email_update_code:{email_idempotency_token('email-update-code', email.lower(), token)}"


def email_change_account_key(event_id):
    """Cache key under which the API notes whose address changed, for longer than the notices are tried."""
    return f"email_change_account:{event_id}"


def _is_address_of_changed_account(email, event_id):
    """None if the account is not known: an API older than the note, or Valkey lost it."""
    try:
        account_id = cache.get(email_change_account_key(event_id))
    except (RedisError, ConnectionInterrupted):
        account_id = None
    if account_id is None:
        return None
    return User.objects.filter(pk=account_id, email__iexact=email, is_active=True).exists()


def _is_current_code(email, token, first_attempt):
    code_key = code_store(cache.get, email_update_code_pointer(email, token))
    if code_key is None:
        # Expired, or issued by an API older than the pointer: the first attempt
        # sends as before, a later one cannot tell and does not.
        return first_attempt
    record = code_store(cache.get, code_key)
    return record is not None and json.loads(record).get("token") == token


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def send_email_update_magic_code(email, token):
    try:
        if not _is_current_code(email, token, first_attempt=not send_email_update_magic_code.request.retries):
            log_outdated_mail(send_email_update_magic_code)
            return

        subject = "Verify your new email address"
        context = {"code": token, "email": email}

        html_content = render_to_string("emails/auth/magic_signin.html", context)
        text_content = generate_plain_text_from_html(html_content)

        recipient = User.objects.filter(email__iexact=email).first()
        wait_for_mail_server(send_email_update_magic_code)
        enqueue_rendered_email(
            recipient_email=email,
            recipient_user=recipient,
            template_key="account.email_update_code",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            expires_in=timedelta(minutes=10),
            idempotency_key=f"email-update-code:{email_idempotency_token('email-update-code', email.lower(), token)}",
        )
        return
    except MailerError as e:
        retry_account_mail(send_email_update_magic_code, e)
    except Exception as e:
        log_exception(e)
        if isinstance(e, OperationalError):
            raise
        return


@shared_task(
    autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=len(LONG_RETRY_DELAYS)
)
def send_email_update_confirmation(email, event_id):
    """
    Tell an address that the email address of an account has changed.

    Args:
        email: The new or the old address; the API queues one task for each
    """
    try:
        # Send the confirmation email
        subject = "Hangar email address successfully updated"
        # Fork (see FORK.md): asked on every attempt. The old address is told that it
        # no longer works, and so is a new one that was replaced in the meantime.
        context = {"email": email, "is_current": _is_address_of_changed_account(email, event_id)}

        html_content = render_to_string("emails/user/email_updated.html", context)
        text_content = generate_plain_text_from_html(html_content)

        recipient = User.objects.filter(email__iexact=email).first()
        wait_for_mail_server(send_email_update_confirmation, LONG_RETRY_DELAYS)
        enqueue_rendered_email(
            recipient_email=email,
            recipient_user=recipient,
            template_key="account.email_updated",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            idempotency_key=(
                f"email-updated:{event_id}:{email_idempotency_token('email-updated-recipient', email.lower())}"
            ),
        )
        return
    except MailerError as e:
        retry_account_mail(send_email_update_confirmation, e, LONG_RETRY_DELAYS)
    except Exception as e:
        log_exception(e)
        if isinstance(e, OperationalError):
            raise
        return
