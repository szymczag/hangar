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
# Third party imports
from django.template.loader import render_to_string

# Module imports
from plane.db.models import User
from plane.mailer.exceptions import MailerError
from plane.mailer.retry import code_store, log_outdated_mail, retry_account_mail, wait_for_mail_server
from plane.mailer.service import enqueue_rendered_email
from plane.mailer.tokens import email_idempotency_token
from plane.settings.redis import redis_instance
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=5)
def magic_link(email, key, token):
    try:
        # Fork (see FORK.md): a code that expired, was used or was replaced by a
        # newer one is not sent, however long this task waited.
        record = code_store(redis_instance().get, key)
        if record is None or json.loads(record).get("token") != token:
            log_outdated_mail(magic_link)
            return

        subject = "Your Hangar login code"
        context = {"code": token, "email": email}

        html_content = render_to_string("emails/auth/magic_signin.html", context)
        text_content = generate_plain_text_from_html(html_content)

        recipient = User.objects.filter(email__iexact=email).first()
        wait_for_mail_server(magic_link)
        enqueue_rendered_email(
            recipient_email=email,
            recipient_user=recipient,
            template_key="auth.magic_signin",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            expires_in=timedelta(minutes=10),
            idempotency_key=f"magic-signin:{email_idempotency_token('magic-signin', key, token)}",
        )
        return
    except MailerError as e:
        retry_account_mail(magic_link, e)
    except Exception as e:
        log_exception(e)
        if isinstance(e, OperationalError):
            raise
        return
