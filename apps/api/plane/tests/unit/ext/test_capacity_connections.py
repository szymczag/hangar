# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The capacity planner holds no database connection while it waits.

It reads every trainer's calendar in up to eight threads, and each thread needs
a connection of its own. If the request keeps its connection meanwhile, or a
thread keeps one while Google answers, a few planner requests take every
connection a bounded pool has and then wait for each other.
"""

from datetime import datetime, timezone

import pytest
from django.db import connection, connections, transaction

from plane.authentication.utils.outbound import OutboundResponse
from plane.ext.capacity import calculation
from plane.ext.capacity import google as google_module
from plane.ext.models import TrainerProfile

START = datetime(2026, 9, 14, tzinfo=timezone.utc)
END = datetime(2026, 9, 21, tzinfo=timezone.utc)


def _open():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    assert connection.connection is not None


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_the_request_gives_its_connection_back_before_the_calendar_reads(workspace, create_user, monkeypatch):
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    request_connection = connections["default"]
    held = []

    def google_busy(trainer, start, end):
        held.append(request_connection.connection is not None)
        return [], "connected", "fresh"

    monkeypatch.setattr(calculation, "_google_busy", google_busy)

    rows = calculation.calculate_workspace_capacity(workspace=workspace, viewer=create_user, start=START, end=END)

    assert held == [False]
    assert [row["trainer_id"] for row in rows] == [str(create_user.id)]


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_a_google_call_holds_no_connection(monkeypatch):
    held = []

    def fetch(*args, **kwargs):
        held.append(connection.connection is not None)
        return OutboundResponse(200, b"{}")

    monkeypatch.setattr(google_module, "fetch_validated", fetch)
    _open()

    google_module._request("GET", "https://www.googleapis.com/x", origin=google_module.GOOGLE_API_ORIGIN)

    assert held == [False]


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_a_google_call_inside_a_transaction_keeps_its_connection(monkeypatch):
    monkeypatch.setattr(google_module, "fetch_validated", lambda *args, **kwargs: OutboundResponse(200, b"{}"))

    with transaction.atomic():
        _open()
        google_module._request("GET", "https://www.googleapis.com/x", origin=google_module.GOOGLE_API_ORIGIN)

        # Closing it would leave connection.connection set and fail only here.
        _open()
