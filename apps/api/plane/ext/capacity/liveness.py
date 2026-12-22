# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Which workshop sessions still count, and how far a block reaches.

Two lifecycle changes, with different meanings:

- **Deleting** a Workshop removes it. Its sessions take nobody's time and count
  in no ledger, workload or report. Calendar invitations for sessions that have
  not ended are withdrawn; events of sessions already delivered stay in the
  calendar as the record of that training.
- **Archiving** is how completed work is put away, by hand or by the project's
  automation. It changes nothing about what already happened: an archived
  Workshop's past sessions stay in every ledger, workload and report, and their
  calendar events stay. Only its sessions that have not ended yet stop taking a
  trainer's time and have their invitations withdrawn -- and come back when the
  Workshop is restored.
"""

from django.db.models import Q

# The buffers each session carries are bounded by the model validators and the
# request validation: preparation and travel-before are each at most a day, so a
# block can start up to two days before its session; travel-after is at most a
# day, so it can end up to one day after.
MAX_BUFFER_BEFORE_MINUTES = 1440 + 1440
MAX_BUFFER_AFTER_MINUTES = 1440


def undeleted_schedule_q(prefix=""):
    """Schedules (reached through ``prefix``) whose Workshop is not deleted."""
    return Q(**{f"{prefix}deleted_at__isnull": True, f"{prefix}issue__deleted_at__isnull": True})


def undeleted_session_q(prefix=""):
    """Sessions (reached through ``prefix``) whose Workshop is not deleted.

    What delivered workload and reports count: archiving does not undo training.
    """
    return Q(**{f"{prefix}deleted_at__isnull": True}) & undeleted_schedule_q(f"{prefix}schedule__")


def occupying_schedule_q(now, prefix=""):
    """Legacy schedules that take a trainer's time: not deleted, and not archived
    unless already over."""
    return undeleted_schedule_q(prefix) & (
        Q(**{f"{prefix}issue__archived_at__isnull": True}) | Q(**{f"{prefix}ends_at__lte": now})
    )


def occupying_session_q(now, prefix=""):
    """Sessions that take a trainer's time: not deleted, and not archived unless
    already over. What conflict checks and the ledger use."""
    return undeleted_session_q(prefix) & (
        Q(**{f"{prefix}schedule__issue__archived_at__isnull": True}) | Q(**{f"{prefix}ends_at__lte": now})
    )


def invited_session_q(prefix=""):
    """Sessions whose invitations belong in the calendar while they lie ahead:
    not deleted and not archived. Callers limit it to sessions not yet ended."""
    return undeleted_session_q(prefix) & Q(**{f"{prefix}schedule__issue__archived_at__isnull": True})
