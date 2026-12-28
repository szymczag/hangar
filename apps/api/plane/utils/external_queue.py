# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging

from amqp.exceptions import AccessRefused, NotFound
from celery import current_app
from django.conf import settings

logger = logging.getLogger("plane.worker")


def check_external_queue() -> None:
    """Say so when slow tasks wait and no worker reads their queue.

    Not a task of its own: beat keeps its entries in the database, so after a
    rollback it would go on sending a task that the older worker does not know.
    """
    for queue in ("external", "bulk"):
        with current_app.connection_for_read() as connection:
            # Outside the try: a refused login is an AccessRefused too.
            channel = connection.default_channel
            try:
                state = channel.queue_declare(queue, passive=True)
            except NotFound:
                continue
            except AccessRefused:
                # RabbitMQ 4.2.7, 4.3.1 and later; older ones answer without any rights.
                if settings.EXTERNAL_QUEUE_ENABLED:
                    logger.error(
                        "The RabbitMQ user has no rights to the queue '%s', so webhooks, exports or other "
                        "slow tasks do not run. Allow this user to configure, write and read the queue.",
                        queue,
                    )
                continue
        if state.message_count and not state.consumer_count:
            logger.error(
                "%s webhooks, exports or other slow tasks wait and no worker reads the queue '%s'. "
                "Start the external worker (HANGAR_WORKER_QUEUE=external). Without it each task "
                "starts six hours late, in the default worker.",
                state.message_count,
                queue,
            )
