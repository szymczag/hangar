# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
import hmac
import json
import logging
import uuid

import requests
from typing import Any, Dict, List, Optional, Union

# Third party imports
from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

# Django imports
from django.conf import settings
from django.db.models import Prefetch, QuerySet
from django.core.serializers.json import DjangoJSONEncoder
from django.template.loader import render_to_string
from django.core.exceptions import ObjectDoesNotExist

# Module imports
from plane.api.email_visibility import trusted_email_scope
from plane.api.serializers import (
    CycleIssueSerializer,
    CycleSerializer,
    IssueCommentSerializer,
    IssueExpandSerializer,
    ModuleIssueSerializer,
    ModuleSerializer,
    ProjectSerializer,
    UserLiteSerializer,
    IntakeIssueSerializer,
)
from plane.db.models import (
    Cycle,
    CycleIssue,
    Issue,
    IssueComment,
    Module,
    ModuleIssue,
    Project,
    User,
    Webhook,
    WebhookLog,
    IntakeIssue,
    IssueLabel,
    IssueAssignee,
)
from plane.bgtasks.issue_activities_task import sanitize_rich_text_payload
from plane.mailer.service import enqueue_rendered_email
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception
from plane.utils.db_error_redaction import loggable_error
from plane.utils.url_security import pinned_fetch, read_capped_body


SERIALIZER_MAPPER = {
    "project": ProjectSerializer,
    "issue": IssueExpandSerializer,
    "cycle": CycleSerializer,
    "module": ModuleSerializer,
    "cycle_issue": CycleIssueSerializer,
    "module_issue": ModuleIssueSerializer,
    "issue_comment": IssueCommentSerializer,
    "user": UserLiteSerializer,
    "intake_issue": IntakeIssueSerializer,
}

MODEL_MAPPER = {
    "project": Project,
    "issue": Issue,
    "cycle": Cycle,
    "module": Module,
    "cycle_issue": CycleIssue,
    "module_issue": ModuleIssue,
    "issue_comment": IssueComment,
    "user": User,
    "intake_issue": IntakeIssue,
}


logger = logging.getLogger("plane.worker")

# Limits on how much of a webhook response is read and stored in the webhook log.
# The body read is held to MAX_WEBHOOK_RESPONSE_SECONDS of wall-clock time by
# read_capped_body.
MAX_WEBHOOK_RESPONSE_BYTES = 10 * 1024
MAX_WEBHOOK_RESPONSE_SECONDS = 30

# Wall-clock bound on one delivery attempt, enforced by Celery on
# webhook_send_task. It also covers what read_capped_body cannot: DNS, connect
# and the response headers. The honest worst case is the 30 s connect timeout,
# 30 s to the first response byte and the 30 s body read (90 s); the soft limit
# leaves headroom above that, and the hard limit gives the soft-limit handler
# time to log the failure and schedule the retry.
WEBHOOK_SOFT_TIME_LIMIT = 120
WEBHOOK_TIME_LIMIT = 150


def get_issue_prefetches():
    return [
        Prefetch("label_issue", queryset=IssueLabel.objects.select_related("label")),
        Prefetch("issue_assignee", queryset=IssueAssignee.objects.select_related("assignee")),
    ]


def save_webhook_log(
    webhook: Webhook,
    request_method: str,
    request_headers: str,
    request_body: str,
    response_status: str,
    response_headers: str,
    response_body: str,
    retry_count: int,
    event_type: str,
) -> None:
    log_data = {
        "workspace_id": str(webhook.workspace_id),
        "webhook": str(webhook.id),
        "event_type": str(event_type),
        "request_method": str(request_method),
        "request_headers": str(request_headers),
        "request_body": str(request_body),
        "response_status": str(response_status),
        "response_headers": str(response_headers),
        "response_body": str(response_body),
        "retry_count": retry_count,
    }

    try:
        WebhookLog.objects.create(**log_data)
        logger.info("Webhook log saved successfully to database")
    except Exception as e:
        log_exception(e, warning=True)
        logger.error(f"Failed to save webhook log: {loggable_error(e)}")


def get_model_data(event: str, event_id: Union[str, List[str]], many: bool = False) -> Dict[str, Any]:
    """
    Retrieve and serialize model data based on the event type.

    Args:
        event (str): The type of event/model to retrieve data for
        event_id (Union[str, List[str]]): The ID or list of IDs of the model instance(s)
        many (bool): Whether to retrieve multiple instances

    Returns:
        Dict[str, Any]: Serialized model data

    Raises:
        ValueError: If serializer is not found for the event
        ObjectDoesNotExist: If model instance is not found
    """
    model = MODEL_MAPPER.get(event)
    if model is None:
        raise ValueError(f"Model not found for event: {event}")

    try:
        if many:
            queryset = model.objects.filter(pk__in=event_id)
        else:
            queryset = model.objects.get(pk=event_id)

        serializer = SERIALIZER_MAPPER.get(event)

        if serializer is None:
            raise ValueError(f"Serializer not found for event: {event}")

        issue_prefetches = get_issue_prefetches()
        if event == "issue":
            if many:
                queryset = queryset.prefetch_related(*issue_prefetches)
            else:
                issue_id = queryset.id
                queryset = model.objects.filter(pk=issue_id).prefetch_related(*issue_prefetches).first()

            context = {"expand": ["labels", "assignees"]}
        else:
            context = {}
        # Payloads go to endpoints only workspace admins can configure, so
        # they carry every member's email address.
        with trusted_email_scope():
            return serializer(queryset, many=many, context=context).data
    except ObjectDoesNotExist:
        raise ObjectDoesNotExist(f"No {event} found with id: {event_id}")


@shared_task
def send_webhook_deactivation_email(webhook_id: str, receiver_id: str, current_site: str, reason: str) -> None:
    """
    Send an email notification when a webhook is deactivated.

    Args:
        webhook_id (str): ID of the deactivated webhook
        receiver_id (str): ID of the user to receive the notification
        current_site (str): Current site URL
        reason (str): Reason for webhook deactivation
    """
    try:
        receiver = User.objects.get(pk=receiver_id)
        webhook = Webhook.objects.get(pk=webhook_id)

        # Get the webhook payload
        subject = "Webhook Deactivated"
        message = f"Webhook {webhook.url} has been deactivated due to failed requests."

        # Send the mail
        context = {
            "email": receiver.email,
            "message": message,
            "webhook_url": f"{current_site}/{str(webhook.workspace.slug)}/settings/webhooks/{str(webhook.id)}",
        }
        html_content = render_to_string("emails/notifications/webhook-deactivate.html", context)
        text_content = generate_plain_text_from_html(html_content)

        enqueue_rendered_email(
            recipient_email=receiver.email,
            recipient_user=receiver,
            template_key="operational.webhook_deactivated",
            subject=subject,
            text_body=text_content,
            html_body=html_content,
            idempotency_key=f"webhook-deactivated:{webhook.id}",
        )
        logger.info("Email sent successfully.")
    except Exception as e:
        log_exception(e, warning=True)
        logger.error(f"Failed to send email: {loggable_error(e)}")


@shared_task(
    bind=True,
    autoretry_for=(requests.RequestException,),
    retry_backoff=600,
    max_retries=5,
    retry_jitter=True,
    soft_time_limit=WEBHOOK_SOFT_TIME_LIMIT,
    time_limit=WEBHOOK_TIME_LIMIT,
)
def webhook_send_task(
    self,
    webhook_id: str,
    slug: str,
    event: str,
    event_data: Optional[Dict[str, Any]],
    action: str,
    current_site: str,
    activity: Optional[Dict[str, Any]],
) -> None:
    """
    Send webhook notifications to configured endpoints.

    Args:
        webhook (str): Webhook ID
        slug (str): Workspace slug
        event (str): Event type
        event_data (Optional[Dict[str, Any]]): Event data to be sent
        action (str): HTTP method/action
        current_site (str): Current site URL
        activity (Optional[Dict[str, Any]]): Activity data
    """
    try:
        webhook = Webhook.objects.get(id=webhook_id, workspace__slug=slug)
        # Fork (FORK.md row 321): turned off while this delivery was queued. Without
        # this, each delivery left for a dead receiver runs into the timeout again.
        if not webhook.is_active:
            logger.info(f"Webhook {webhook.id} is not active, delivery skipped")
            return

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Autopilot",
            "X-Hangar-Delivery": str(uuid.uuid4()),
            "X-Hangar-Event": event,
        }

        # # Your secret key
        event_data = json.loads(json.dumps(event_data, cls=DjangoJSONEncoder)) if event_data is not None else None

        activity = json.loads(json.dumps(activity, cls=DjangoJSONEncoder)) if activity is not None else None

        action = {
            "POST": "create",
            "PATCH": "update",
            "PUT": "update",
            "DELETE": "delete",
        }.get(action, action)

        payload = {
            "event": event,
            "action": action,
            "webhook_id": str(webhook.id),
            "workspace_id": str(webhook.workspace_id),
            "workspace_slug": slug,
            "data": event_data,
            "activity": activity,
        }

        # Use HMAC for generating signature
        if webhook.secret_key:
            hmac_signature = hmac.new(
                webhook.secret_key.encode("utf-8"),
                json.dumps(payload).encode("utf-8"),
                hashlib.sha256,
            )
            signature = hmac_signature.hexdigest()
            headers["X-Hangar-Signature"] = signature
    except Exception as e:
        log_exception(e)
        logger.error(f"Failed to send webhook: {loggable_error(e)}")
        return

    try:
        # Resolve + validate the webhook URL and pin the connection to the
        # validated IP. Pinning closes the DNS-rebinding TOCTOU (validating the
        # name then letting requests re-resolve it lets an attacker swap in an
        # internal IP between the two lookups). Redirects are never followed, so
        # a 3xx Location cannot bounce the request to an internal address
        # (GHSA-mq87-52pf-hm3h / cluster C).
        response = pinned_fetch(
            "POST",
            webhook.url,
            allowed_ips=settings.WEBHOOK_ALLOWED_IPS,
            allowed_hosts=settings.WEBHOOK_ALLOWED_HOSTS,
            headers=headers,
            json=payload,
            timeout=30,
            stream=True,
        )
        # Only the start of the response body is kept for the webhook log;
        # read_capped_body closes the response.
        body, truncated = read_capped_body(response, MAX_WEBHOOK_RESPONSE_BYTES, MAX_WEBHOOK_RESPONSE_SECONDS)
        response_body = body.decode("utf-8", errors="replace") + ("... [truncated]" if truncated else "")

        # Log the webhook request
        save_webhook_log(
            webhook=webhook,
            request_method=action,
            request_headers=headers,
            request_body=payload,
            response_status=response.status_code,
            response_headers=response.headers,
            response_body=response_body,
            retry_count=self.request.retries,
            event_type=event,
        )
        logger.info(f"Webhook {webhook.id} sent successfully")
    except (requests.RequestException, SoftTimeLimitExceeded) as e:
        # Log the failed webhook request. A delivery that runs out of time is a
        # transport failure like any other: logged, retried, and deactivated
        # only once the retries are spent.
        save_webhook_log(
            webhook=webhook,
            request_method=action,
            request_headers=headers,
            request_body=payload,
            response_status=500,
            response_headers="",
            response_body=str(e),
            retry_count=self.request.retries,
            event_type=event,
        )
        logger.error(f"Webhook {webhook.id} failed with error: {e}")
        # Retry logic
        if self.request.retries >= self.max_retries:
            Webhook.objects.filter(pk=webhook.id).update(is_active=False)
            if webhook:
                # send email for the deactivation of the webhook
                send_webhook_deactivation_email.delay(
                    webhook_id=webhook.id,
                    receiver_id=webhook.created_by_id,
                    reason=str(e),
                    current_site=current_site,
                )
            return
        raise requests.RequestException()

    except ValueError as e:
        # SSRF validation failure (blocked/internal target or unresolvable host).
        # Not retryable — record it so the failure is visible to the admin, but
        # do not raise (no Celery retry) and do not auto-deactivate (the cause
        # may be transient DNS).
        save_webhook_log(
            webhook=webhook,
            request_method=action,
            request_headers=headers,
            request_body=payload,
            response_status=400,
            response_headers="",
            response_body=f"Webhook URL rejected: {e}",
            retry_count=self.request.retries,
            event_type=event,
        )
        logger.warning(f"Webhook {webhook.id} URL rejected: {e}")
        return

    except Exception as e:
        log_exception(e)
        return


def get_active_webhooks(event: str, slug: str) -> QuerySet[Webhook]:
    """The workspace's active webhooks that subscribe to the event."""
    webhooks = Webhook.objects.filter(workspace__slug=slug, is_active=True)

    if event == "project":
        webhooks = webhooks.filter(project=True)

    if event == "issue":
        webhooks = webhooks.filter(issue=True)

    if event == "module" or event == "module_issue":
        webhooks = webhooks.filter(module=True)

    if event == "cycle" or event == "cycle_issue":
        webhooks = webhooks.filter(cycle=True)

    if event == "issue_comment":
        webhooks = webhooks.filter(issue_comment=True)

    return webhooks


@shared_task
def webhook_activity(
    event: str,
    verb: str,
    field: Optional[str],
    old_value: Any,
    new_value: Any,
    actor_id: str | uuid.UUID,
    slug: str,
    current_site: str,
    event_id: str | uuid.UUID,
    old_identifier: Optional[str],
    new_identifier: Optional[str],
) -> None:
    """
    Process and send webhook notifications for various activities in the system.

    This task filters relevant webhooks based on the event type and sends notifications
    to all active webhooks for the workspace.

    Args:
        event (str): Type of event (project, issue, module, cycle, issue_comment)
        verb (str): Action performed (created, updated, deleted)
        field (Optional[str]): Name of the field that was changed
        old_value (Any): Previous value of the field
        new_value (Any): New value of the field
        actor_id (str | uuid.UUID): ID of the user who performed the action
        slug (str): Workspace slug
        current_site (str): Current site URL
        event_id (str | uuid.UUID): ID of the event object
        old_identifier (Optional[str]): Previous identifier if any
        new_identifier (Optional[str]): New identifier if any

    Returns:
        None

    Note:
        The function silently returns on ObjectDoesNotExist exceptions to handle
        race conditions where objects might have been deleted.
    """
    try:
        # Fork (see FORK.md): the payload is the same for every webhook, so it is built once.
        webhooks = list(get_active_webhooks(event, slug))
        if not webhooks:
            return

        event_data = {"id": event_id} if verb == "deleted" else get_model_data(event=event, event_id=event_id)
        actor = get_model_data(event="user", event_id=actor_id)

        for webhook in webhooks:
            webhook_send_task.delay(
                webhook_id=webhook.id,
                slug=slug,
                event=event,
                event_data=event_data,
                action=verb,
                current_site=current_site,
                activity={
                    "field": field,
                    "new_value": new_value,
                    "old_value": old_value,
                    "actor": actor,
                    "old_identifier": old_identifier,
                    "new_identifier": new_identifier,
                },
            )
        return
    except Exception as e:
        # Return if a does not exist error occurs
        if isinstance(e, ObjectDoesNotExist):
            return
        log_exception(e)
        return


@shared_task
def model_activity(model_name, model_id, requested_data, current_instance, actor_id, slug, origin=None):
    """Function takes in two json and computes differences between keys of both the json"""
    # Fork (see FORK.md): without a webhook for this event there is nothing to compare or queue.
    # webhook_activity looks again, so one switched off in between gets nothing.
    if not get_active_webhooks(model_name, slug).exists():
        return

    # Fork (see FORK.md): an empty current_instance is a creation, like None.
    if not current_instance:
        webhook_activity.delay(
            event=model_name,
            verb="created",
            field=None,
            old_value=None,
            new_value=None,
            actor_id=actor_id,
            slug=slug,
            current_site=origin,
            event_id=model_id,
            old_identifier=None,
            new_identifier=None,
        )
        return

    # Fork (see FORK.md): rich-text values (description_html, comment_html) reach a
    # webhook's old_value/new_value only through the shared HTML allowlist, whatever
    # the view passed; the same guard issue_activity applies to the activity log.
    requested_data = json.loads(sanitize_rich_text_payload(json.dumps(requested_data, cls=DjangoJSONEncoder)))
    current_instance = json.loads(sanitize_rich_text_payload(current_instance))

    # Loop through all keys in requested data and check the current value and requested value
    for key in requested_data:
        # Check if key is present in current instance or not
        if key in current_instance:
            current_value = current_instance.get(key, None)
            requested_value = requested_data.get(key, None)
            if current_value != requested_value:
                webhook_activity.delay(
                    event=model_name,
                    verb="updated",
                    field=key,
                    old_value=current_value,
                    new_value=requested_value,
                    actor_id=actor_id,
                    slug=slug,
                    current_site=origin,
                    event_id=model_id,
                    old_identifier=None,
                    new_identifier=None,
                )

    return
