# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``webhook_activity`` reports a failure through ``log_exception`` only.

It writes nothing to standard output, with DEBUG on or off, so an error reaches
the logs once and through the configured handlers.
"""

from unittest import mock

import pytest

from plane.bgtasks.webhook_task import webhook_activity


@pytest.mark.unit
@pytest.mark.parametrize("debug", [True, False])
def test_failure_is_logged_and_not_printed(settings, capsys, debug):
    settings.DEBUG = debug
    error = RuntimeError("webhook lookup failed")

    with (
        mock.patch("plane.bgtasks.webhook_task.Webhook.objects.filter", side_effect=error),
        mock.patch("plane.bgtasks.webhook_task.log_exception") as log_exception,
    ):
        webhook_activity(
            event="issue",
            verb="created",
            field=None,
            old_value=None,
            new_value=None,
            actor_id=None,
            slug="test-workspace",
            current_site="http://testserver",
            event_id=None,
            old_identifier=None,
            new_identifier=None,
        )

    log_exception.assert_called_once_with(error)
    assert capsys.readouterr().out == ""
