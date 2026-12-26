# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``model_activity`` sends rich-text webhook values through the HTML allowlist.

Whatever a view passes as ``requested_data`` or ``current_instance``, the
``description_html`` and ``comment_html`` values that reach ``webhook_activity``
as ``new_value``/``old_value`` are sanitized; other fields pass unchanged.
"""

import json
from unittest import mock

import pytest

from plane.bgtasks.webhook_task import model_activity
from plane.utils.content_validator import validate_html_content

UNSAFE = '<script>alert(1)</script><img src="x" onerror="alert(2)"><a href="javascript:alert(3)">x</a>'


@pytest.fixture(autouse=True)
def active_webhook():
    with mock.patch("plane.bgtasks.webhook_task.get_active_webhooks") as get_active_webhooks:
        get_active_webhooks.return_value.exists.return_value = True
        yield


def assert_clean(html, text):
    for marker in ("<script", "onerror", "javascript:"):
        assert marker not in html
    assert text in html


@pytest.mark.unit
@pytest.mark.parametrize("model_name, field", [("issue", "description_html"), ("issue_comment", "comment_html")])
def test_updated_rich_text_is_sanitized(model_name, field):
    current_instance = json.dumps({field: f"<p>before</p>{UNSAFE}", "name": "Old"})

    with mock.patch("plane.bgtasks.webhook_task.webhook_activity") as webhook_activity:
        model_activity(
            model_name=model_name,
            model_id="00000000-0000-0000-0000-000000000001",
            requested_data={field: f"<p>after</p>{UNSAFE}", "name": "New"},
            current_instance=current_instance,
            actor_id=None,
            slug="test-workspace",
        )

    sent = {call.kwargs["field"]: call.kwargs for call in webhook_activity.delay.call_args_list}
    assert_clean(sent[field]["new_value"], "after")
    assert_clean(sent[field]["old_value"], "before")
    assert sent["name"]["old_value"] == "Old"
    assert sent["name"]["new_value"] == "New"


@pytest.mark.unit
@pytest.mark.parametrize("model_name, field", [("issue", "description_html"), ("issue_comment", "comment_html")])
def test_editor_mentions_pass_unchanged(model_name, field):
    user_id = "6f1c2b9e-3d4a-4f5b-8c7d-9e0f1a2b3c4d"
    work_item_id = "0b1c2d3e-4f5a-4b6c-8d7e-8f9a0b1c2d3e"
    mention = f'<mention-component entity_name="user_mention" entity_identifier="{user_id}"></mention-component>'
    reference = f'<mention-component entity_name="issue" entity_identifier="{work_item_id}"></mention-component>'
    html = f"<p>Ping {mention} about {reference}</p>"

    with mock.patch("plane.bgtasks.webhook_task.webhook_activity") as webhook_activity:
        model_activity(
            model_name=model_name,
            model_id="00000000-0000-0000-0000-000000000001",
            requested_data={field: html},
            current_instance=json.dumps({field: "<p>before</p>"}),
            actor_id=None,
            slug="test-workspace",
        )

    assert webhook_activity.delay.call_args.kwargs["new_value"] == html


@pytest.mark.unit
@pytest.mark.parametrize("model_name, field", [("issue", "description_html"), ("issue_comment", "comment_html")])
def test_work_item_embed_matches_stored_html(model_name, field):
    """A webhook carries exactly what the serializers store for the editor's work item embed."""
    work_item_id = "0b1c2d3e-4f5a-4b6c-8d7e-8f9a0b1c2d3e"
    html = (
        f'<p>See</p><issue-embed-component id="{work_item_id}" entity_name="issue" '
        f'entity_identifier="{work_item_id}" project_identifier="BRD"></issue-embed-component>'
    )

    with mock.patch("plane.bgtasks.webhook_task.webhook_activity") as webhook_activity:
        model_activity(
            model_name=model_name,
            model_id="00000000-0000-0000-0000-000000000001",
            requested_data={field: html},
            current_instance=json.dumps({field: "<p>before</p>"}),
            actor_id=None,
            slug="test-workspace",
        )

    assert webhook_activity.delay.call_args.kwargs["new_value"] == validate_html_content(html)[2]


@pytest.mark.unit
def test_empty_current_instance_is_a_creation():
    with mock.patch("plane.bgtasks.webhook_task.webhook_activity") as webhook_activity:
        model_activity(
            model_name="issue_comment",
            model_id="00000000-0000-0000-0000-000000000001",
            requested_data={"comment_html": "<p>new</p>"},
            current_instance="",
            actor_id=None,
            slug="test-workspace",
        )

    webhook_activity.delay.assert_called_once()
    assert webhook_activity.delay.call_args.kwargs["verb"] == "created"
