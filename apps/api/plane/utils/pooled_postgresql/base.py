# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Django's PostgreSQL backend, for the API's connection pool only."""

import threading
import time

from django.db.backends.postgresql import base


class DatabaseWrapper(base.DatabaseWrapper):
    """
    Replaces every idle connection as soon as one turns out to be broken.

    After a restart of the database all idle connections are broken. The pool's
    own check finds them one at a time and waits 1, 2 and 4 seconds in between,
    so a request that meets a few of them fails with a timeout.
    """

    # All threads of a process share the pool of an alias, and so these.
    _drain_lock = threading.Lock()
    _drained_at = {}

    def get_new_connection(self, conn_params):
        asked_at = time.monotonic()
        connection = super().get_new_connection(conn_params)
        try:
            self.pool.check_connection(connection)
            return connection
        except self.Database.Error:
            self.pool.putconn(connection)

        with self._drain_lock:
            # Of many requests that find a broken connection at once, the first
            # one empties the pool. No connection from before that is served
            # again, so the others only have to ask once more.
            if asked_at >= self._drained_at.get(self.alias, 0):
                self.pool.drain()
                self._drained_at[self.alias] = time.monotonic()
        return super().get_new_connection(conn_params)
