# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Each database alias is released or kept on its own."""

import pytest
from django.db import connections, transaction
from django.db.utils import ConnectionHandler

from plane.utils import database_connections


def _query(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone()[0]


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("busy, idle", [("default", "replica"), ("replica", "default")])
def test_a_transaction_on_one_alias_does_not_keep_the_other(busy, idle, monkeypatch):
    settings = connections["default"].settings_dict
    handler = ConnectionHandler({"default": settings, "replica": settings})
    monkeypatch.setattr(database_connections, "connections", handler)
    # transaction.atomic(using=...) looks the alias up here.
    monkeypatch.setattr(transaction, "connections", handler)
    try:
        # Both aliases exist in this order, so each case has the busy one in another place.
        for alias in ("default", "replica"):
            _query(handler[alias])

        with transaction.atomic(using=busy):
            _query(handler[busy])
            database_connections.release_database_connections()

            assert handler[idle].connection is None
            assert _query(handler[busy]) == 1
    finally:
        handler.close_all()
