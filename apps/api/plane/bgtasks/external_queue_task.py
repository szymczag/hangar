# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging

from amqp.exceptions import NotFound
from celery import current_app, shared_task

logger = logging.getLogger("plane.worker")


@shared_task
def check_external_queue() -> None:
    """Say so when slow tasks wait and no worker reads their queue."""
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
