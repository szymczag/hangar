# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from urllib.parse import urlencode

# Third party imports
from celery import shared_task
from django.db import OperationalError

# Django imports
# Third party imports
from django.template.loader import render_to_string
from django.utils import timezone

# Module imports
from plane.authentication.services.invitations import project_invitation_expires_at
from plane.db.models import Project, ProjectMemberInvite, User
from plane.mailer.exceptions import MailerError
from plane.mailer.retry import LONG_RETRY_DELAYS, log_outdated_mail, retry_account_mail, wait_for_mail_server
from plane.mailer.service import enqueue_rendered_email
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception


@shared_task(
    autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=len(LONG_RETRY_DELAYS)
)
def project_invitation(email, project_id, token, current_site, invitor):
    try:
        user = User.objects.get(email=invitor)
        project = Project.objects.get(pk=project_id)
        project_member_invite = ProjectMemberInvite.objects.get(token=token, email=email)
        if project_member_invite.responded_at or project_invitation_expires_at(project_member_invite) <= timezone.now():
            log_outdated_mail(project_invitation)
            return

        # The page accepts with the token. It is only ever sent to the invited mailbox.
        query = urlencode(
            {
                "invitation_id": project_member_invite.id,
                "slug": project.workspace.slug,
                "project_id": project_id,
                "token": token,
            }
        )
        abs_url = f"{current_site}/project-invitations/?{query}"

        subject = "You have a Hangar project invitation"

        context = {
            "email": email,
            "first_name": user.first_name,
            "project_name": project.name,
            "invitation_url": abs_url,
            "current_site": current_site,
        }

        html_content = render_to_string("emails/invitations/project_invitation.html", context)

        text_content = generate_plain_text_from_html(html_content)

        project_member_invite.message = text_content
        # Fork (see FORK.md): the worker has no current user, so a plain save()
        # would reset created_by to NULL (BaseModel.save), and the sender decides
        # whether accepting may add somebody to the workspace.
        project_member_invite.save(update_fields=["message", "updated_at"], disable_auto_set_user=True)

        recipient = User.objects.filter(email__iexact=email).first()
        wait_for_mail_server(project_invitation, LONG_RETRY_DELAYS)
        enqueue_rendered_email(
            recipient_email=email,
            recipient_user=recipient,
            template_key="invitation.project_known" if recipient else "invitation.project",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            idempotency_key=f"project-invitation:{project_member_invite.id}",
        )
        return
    except (Project.DoesNotExist, ProjectMemberInvite.DoesNotExist):
        return
    except MailerError as e:
        retry_account_mail(project_invitation, e, LONG_RETRY_DELAYS)
    except Exception as e:
        log_exception(e)
        if isinstance(e, OperationalError):
            raise
        return
