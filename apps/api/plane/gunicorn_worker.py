# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The gunicorn worker of the API. Only the production image has gunicorn."""

import sys

from gunicorn.arbiter import Arbiter
from uvicorn.workers import UvicornWorker

from plane.utils.draining_server import DrainingServer


class DrainingUvicornWorker(UvicornWorker):
    async def _serve(self):
        # UvicornWorker._serve with another server class.
        self.config.app = self.wsgi
        server = DrainingServer(config=self.config)
        self._install_sigquit_handler()
        await server.serve(sockets=self.sockets)
        if not server.started:
            sys.exit(Arbiter.WORKER_BOOT_ERROR)
