# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from celery.worker.request import Request as CeleryRequest

from plane.utils.logging import failing_task


class Request(CeleryRequest):
    """Tells the log filter which task failed.

    When a pool process dies, for example killed for its memory use, Celery logs
    "Task handler raised error" without the task's name or id.
    """

    def on_failure(self, *args, **kwargs):
        token = failing_task.set((self.name, self.id))
        try:
            return super().on_failure(*args, **kwargs)
        finally:
            failing_task.reset(token)
