# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import asyncio
import time

from uvicorn.server import Server


class DrainingServer(Server):
    """
    uvicorn's server, without the requests it loses when it stops.

    A worker stops after `--max-requests`. uvicorn then closes every idle
    connection at once, and a reverse proxy that is just sending a request over
    one of them gets a connection reset. It answers 502, because it must not
    repeat a POST or PATCH. This server first asks its clients to close.
    """

    async def _notify(self):
        # Tell gunicorn that the worker is alive, as uvicorn's main loop did
        # until the stop. gunicorn kills a worker it has not heard from in time.
        if self.config.callback_notify is not None:
            await self.config.callback_notify()

    async def shutdown(self, sockets=None):
        await self._notify()

        # Go on serving, and ask with every response to close its connection.
        # Connections nobody uses reach the keep-alive timeout meanwhile. The
        # list is extended in place, because open connections hold it too.
        self.server_state.default_headers.append((b"connection", b"close"))
        await asyncio.sleep(self.config.timeout_keep_alive + 0.5)

        # Then take no new connections and answer the last ones accepted.
        for server in self.servers:
            server.close()
        deadline = time.monotonic() + 2
        await asyncio.sleep(0.1)
        while self.server_state.connections and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

        # Not repeated from here on, so that a request that hangs is still killed.
        await self._notify()
        await super().shutdown(sockets=sockets)
