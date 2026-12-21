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

UNSAFE = '<script>alert(1)</script><img src="x" onerror="alert(2)"><a href="javascript:alert(3)">x</a>'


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
