# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import connections


def release_database_connections():
    """
    Give this thread's database connections back before a wait without queries.

    The next query opens or borrows one again. Django's close_old_connections()
    is not safe for this: inside transaction.atomic() it closes the connection
    and the transaction is lost. Here such a connection stays open.

    Do not call it while an .iterator() is open, because its server-side cursor
    is lost, or with autocommit switched off outside transaction.atomic().
    """
    for connection in connections.all(initialized_only=True):
        if not connection.in_atomic_block:
            connection.close_if_unusable_or_obsolete()
