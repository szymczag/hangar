# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging

from amqp.exceptions import NotFound
from celery import current_app

logger = logging.getLogger("plane.worker")


def check_external_queue() -> None:
    """Say so when slow tasks wait and no worker reads their queue.

    Not a task of its own: beat keeps its entries in the database, so after a
    rollback it would go on sending a task that the older worker does not know.
    """
    for queue in ("external", "bulk"):
        with current_app.connection_for_read() as connection:
            try:
                state = connection.default_channel.queue_declare(queue, passive=True)
            except NotFound:
                continue
        if state.message_count and not state.consumer_count:
            logger.error(
                "%s webhooks, exports or other slow tasks wait and no worker reads the queue '%s'. "
                "Start the external worker (HANGAR_WORKER_QUEUE=external). Without it each task "
                "starts six hours late, in the default worker.",
                state.message_count,
                queue,
            )
