# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Which workshops still take a trainer's time, and how far a block reaches.

A Workshop whose work item is deleted or archived no longer takes anybody's
time. Its sessions stay in the database -- archiving is reversible, and the
outbox still owes the calendar a withdrawal -- so every question about
availability, workload or reporting filters on the work item, not only on the
session row.
"""

from django.db.models import Q

# The buffers each session carries are bounded by the model validators and the
# request validation: preparation and travel-before are each at most a day, so a
# block can start up to two days before its session; travel-after is at most a
# day, so it can end up to one day after.
MAX_BUFFER_BEFORE_MINUTES = 1440 + 1440
MAX_BUFFER_AFTER_MINUTES = 1440


def live_schedule_q(prefix=""):
    """Schedules (reached through ``prefix``) whose Workshop still counts."""
    return Q(
        **{
            f"{prefix}deleted_at__isnull": True,
            f"{prefix}issue__deleted_at__isnull": True,
            f"{prefix}issue__archived_at__isnull": True,
        }
    )


def live_session_q(prefix=""):
    """Sessions (reached through ``prefix``) whose Workshop still counts."""
    return Q(**{f"{prefix}deleted_at__isnull": True}) & live_schedule_q(f"{prefix}schedule__")
