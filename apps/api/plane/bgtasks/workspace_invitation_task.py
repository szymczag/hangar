# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
# Third party imports
from celery import shared_task
from django.db import OperationalError

# Django imports
from django.template.loader import render_to_string
from django.utils import timezone

# Module imports
from plane.authentication.services.invitations import is_unanswered
from plane.db.models import User, Workspace, WorkspaceMemberInvite
from plane.mailer.exceptions import MailerError
from plane.mailer.retry import LONG_RETRY_DELAYS, log_outdated_mail, retry_account_mail, wait_for_mail_server
from plane.mailer.service import enqueue_rendered_email
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception


@shared_task(
    autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=len(LONG_RETRY_DELAYS)
)
def workspace_invitation(email, workspace_id, token, current_site, inviter):
    try:
        user = User.objects.get(email=inviter)

        workspace = Workspace.objects.get(pk=workspace_id)
        workspace_member_invite = WorkspaceMemberInvite.objects.get(token=token, email=email)
        expires_at = workspace_member_invite.expires_at
        if not is_unanswered(workspace_member_invite) or (expires_at and expires_at <= timezone.now()):
            log_outdated_mail(workspace_invitation)
            return

        # Relative link
        relative_link = (
            f"/workspace-invitations/?invitation_id={workspace_member_invite.id}&slug={workspace.slug}&token={token}"  # noqa: E501
        )

        # The complete url including the domain
        abs_url = str(current_site) + relative_link

        subject = "You have a Hangar workspace invitation"

        context = {
            "email": email,
            "first_name": user.first_name or user.display_name or user.email,
            "workspace_name": workspace.name,
            "abs_url": abs_url,
        }

        html_content = render_to_string("emails/invitations/workspace_invitation.html", context)

        text_content = generate_plain_text_from_html(html_content)

        workspace_member_invite.message = text_content
        # Fork (see FORK.md): the worker has no current user, so a plain save()
        # would reset created_by to NULL (BaseModel.save) and the sender would
        # lose the invitation they may manage. Write the message only.
        workspace_member_invite.save(update_fields=["message", "updated_at"], disable_auto_set_user=True)

        recipient = User.objects.filter(email__iexact=email).first()
        wait_for_mail_server(workspace_invitation, LONG_RETRY_DELAYS)
        enqueue_rendered_email(
            recipient_email=email,
            recipient_user=recipient,
            template_key="invitation.workspace_known" if recipient else "invitation.workspace",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            # Fork (see FORK.md): one email per sending. Resending moves the
            # expiry; a retry of this task does not.
            idempotency_key=(
                f"workspace-invitation:{workspace_member_invite.id}"
                f":{int(workspace_member_invite.expires_at.timestamp())}"
            ),
        )
        return
    except (Workspace.DoesNotExist, WorkspaceMemberInvite.DoesNotExist):
        return
    except MailerError as e:
        retry_account_mail(workspace_invitation, e, LONG_RETRY_DELAYS)
    except Exception as e:
        log_exception(e)
        if isinstance(e, OperationalError):
            raise
        return
