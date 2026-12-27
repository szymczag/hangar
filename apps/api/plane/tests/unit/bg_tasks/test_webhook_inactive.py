# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Deliveries still queued for a webhook that was turned off are dropped (FORK.md row 321)."""

import logging
from unittest.mock import patch

import pytest
import requests

from plane.bgtasks import webhook_task
from plane.db.models import Webhook, WebhookLog


def deliver(webhook, retries=0):
    return webhook_task.webhook_send_task.apply(
        kwargs={
            "webhook_id": str(webhook.id),
            "slug": webhook.workspace.slug,
            "event": "issue",
            "event_data": {"id": "1"},
            "action": "POST",
            "current_site": "https://hangar.example.com",
            "activity": None,
        },
        retries=retries,
    )


@pytest.mark.unit
@pytest.mark.django_db
def test_spent_retries_turn_the_webhook_off_and_the_rest_is_skipped(workspace, caplog):
    webhook = Webhook.objects.create(workspace=workspace, url="https://example.com/hook")
    with (
        patch.object(webhook_task, "pinned_fetch", side_effect=requests.ConnectionError("refused")) as fetch,
        patch.object(webhook_task.send_webhook_deactivation_email, "delay") as mail,
        patch.object(logging.getLogger("plane.worker"), "propagate", True),
        caplog.at_level(logging.INFO, logger="plane.worker"),
    ):
        deliver(webhook, retries=webhook_task.webhook_send_task.max_retries)
        webhook.refresh_from_db()
        assert webhook.is_active is False
        assert (fetch.call_count, mail.call_count, WebhookLog.objects.count()) == (1, 1, 1)

        assert deliver(webhook).successful()
        assert deliver(webhook, retries=webhook_task.webhook_send_task.max_retries).successful()

    assert (fetch.call_count, mail.call_count, WebhookLog.objects.count()) == (1, 1, 1)
    assert caplog.text.count(f"Webhook {webhook.id} is not active, delivery skipped") == 2
