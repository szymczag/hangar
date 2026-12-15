# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sweep description images that were never bound and that nothing embeds.

Fork (FORK.md row 243). A create dialog uploads its images before the record
exists (``ISSUE_DESCRIPTION``, ``DRAFT_ISSUE_DESCRIPTION``), and the public
board uploads a comment image before the comment (``COMMENT_DESCRIPTION``).
Each is bound once its record is saved. One whose record never is stays
behind, bound to no work item, draft, comment or page. Such an image is a
candidate once it is older than ``UNBOUND_IMAGE_RETENTION``, and is deleted
when no stored text of its workspace embeds its id.

``settings.UNBOUND_IMAGE_SWEEP`` chooses what a run does: ``off`` nothing,
``dry-run`` (the default) logs every image it would delete, ``on`` deletes.

What counts as a reference (``plane.db.embedded_images`` names the columns):

- every column named ``description_html``, ``description_json``,
  ``description_binary``, ``comment_html`` or ``comment_json`` in any model,
  and the columns copied into descriptions (a Workshop checklist item's);
- read with raw SQL, so soft-deleted and archived rows count, and so do the
  history tables (page versions, work item description versions and
  description versions), which the editor restores from. Soft-deleted
  records are kept for ``HARD_DELETE_AFTER_DAYS`` so they can be recovered;
  their images go once ``hard_delete`` removes the row;
- the Yjs state the live server stores (``description_binary``), searched as
  bytes. Unstored state lasts at most the live server's ten-second store
  debounce, far inside the retention period.

How a run is bounded:

- one run at a time (a cache lock); a run looks at no more than
  ``SWEEP_MAX_CANDIDATES`` images, continuing after the last one the
  previous run looked at, and wraps around;
- each batch scans each column once: the dashed UUIDs in it are extracted
  and intersected with the batch, in the workspaces of the batch (a table
  without a ``workspace`` column through the parent that has one);
- every statement runs under ``statement_timeout`` and ``lock_timeout``; a
  batch that hits either has its rows rolled back, is logged at ERROR with its
  ids, and is passed over, so the next batch and the next run go on after it.
  A timeout after the storage delete leaves rows whose objects are gone; they
  are still unbound and go on a later pass.

How a delete is made safe:

- the search runs without locks. The images it leaves are then locked
  ``FOR UPDATE SKIP LOCKED``: an image a description save is embedding is
  held ``FOR KEY SHARE`` by that save and skipped, and a bind in progress
  holds its row too. The locked rows must still be unbound;
- the references of exactly those rows are searched again, under the lock,
  immediately before the delete;
- an object another row names, deleted or not, stays in storage; storage
  deletes first, and when it does not confirm, the batch rolls back.
"""

import logging
from datetime import timedelta

from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, connection, models, transaction
from django.utils import timezone

from plane.db.embedded_images import UNBOUND_IMAGE_ENTITY_TYPES, UUID_PATTERN, is_reference_field
from plane.db.models import FileAsset
from plane.settings.storage import S3Storage

log = logging.getLogger(__name__)

SWEEP_OFF = "off"
SWEEP_DRY_RUN = "dry-run"
SWEEP_ON = "on"
SWEEP_MODES = (SWEEP_OFF, SWEEP_DRY_RUN, SWEEP_ON)

# Long enough for a create dialog left open, or a comment left unsent, to be
# saved; the binding then claims the image as before.
UNBOUND_IMAGE_RETENTION = timedelta(days=30)

SWEEP_BATCH_SIZE = 200
SWEEP_MAX_CANDIDATES = 2000
STATEMENT_TIMEOUT = "120s"
LOCK_TIMEOUT = "5s"
# query_canceled (statement timeout) and lock_not_available (lock timeout).
TIMEOUT_SQLSTATES = frozenset({"57014", "55P03"})

RUN_LOCK_KEY = "unbound-image-sweep:running"
RUN_LOCK_TTL = 60 * 60
CURSOR_KEY = "unbound-image-sweep:cursor"


class UnboundImageSweepError(Exception):
    pass


def reference_columns():
    """``(model, field, workspace)`` for every stored column that may embed an
    image id. ``workspace`` is how a row reaches its workspace: ``None`` for
    the model's own ``workspace`` column, the foreign key to a parent that has
    one, or ``False`` when there is none."""
    columns = []
    for model in apps.get_models():
        if model._meta.proxy or not model._meta.managed:
            continue
        fields = [
            field
            for field in model._meta.concrete_fields
            if isinstance(field, (models.TextField, models.JSONField, models.BinaryField))
            and is_reference_field(model, field)
        ]
        if not fields:
            continue
        columns.extend((model, field, _workspace_path(model)) for field in fields)
    return columns


def _has_workspace(model):
    return any(field.name == "workspace" for field in model._meta.concrete_fields)


def _workspace_path(model):
    """Only a non-null foreign key is a way to the workspace: the search
    joins through it, and a row with a null key would drop out of the join.
    Without one, the table counts as having no workspace and its references
    count in every workspace."""
    if _has_workspace(model):
        return None
    for field in model._meta.concrete_fields:
        if isinstance(field, models.ForeignKey) and not field.null and _has_workspace(field.related_model):
            return field
    return False


def _text(field, column):
    if isinstance(field, models.BinaryField):
        return f"lower(encode(t.{column}, 'escape'))"
    if isinstance(field, models.JSONField):
        return f"lower(t.{column}::text)"
    return f"lower(t.{column})"


def referenced_ids(candidates):
    """The ids among ``candidates`` (``{id: workspace id}``) that a stored
    text of their own workspace embeds, soft-deleted rows and history
    included. A column with no way to a workspace counts in any workspace."""
    wanted = {str(asset_id): str(workspace_id) for asset_id, workspace_id in candidates.items()}
    if not wanted:
        return set()
    workspaces = sorted(set(wanted.values()))
    found = set()
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        for model, field, path in reference_columns():
            remaining = sorted(set(wanted) - found)
            if not remaining:
                break
            table = quote(model._meta.db_table)
            text = _text(field, quote(field.column))
            if path is None:
                join, owner = "", f"t.{quote(model._meta.get_field('workspace').column)}"
            elif path is False:
                join, owner = "", "NULL"
            else:
                parent = path.related_model
                join = (
                    f" JOIN {quote(parent._meta.db_table)} p"
                    f" ON p.{quote(parent._meta.pk.column)} = t.{quote(path.column)}"
                )
                owner = f"p.{quote(parent._meta.get_field('workspace').column)}"
            scope = f" AND {owner} = ANY(%s::uuid[])" if owner != "NULL" else ""
            params = [UUID_PATTERN, remaining] + ([workspaces] if scope else [])
            # Names come from the model registry and are quoted; values are bound.
            cursor.execute(
                f"SELECT DISTINCT m.token[1], {owner}::text FROM {table} t{join}"  # noqa: S608
                f" CROSS JOIN LATERAL regexp_matches({text}, %s, 'g') AS m(token)"
                f" WHERE m.token[1] = ANY(%s::text[]){scope}",
                params,
            )
            for token, workspace_id in cursor.fetchall():
                if workspace_id is None or wanted.get(token) == workspace_id:
                    found.add(token)
    return found


def unbound_images(now=None):
    """Unbound description images old enough to be swept, deleted or not."""
    cutoff = (now or timezone.now()) - UNBOUND_IMAGE_RETENTION
    return FileAsset.all_objects.filter(
        entity_type__in=UNBOUND_IMAGE_ENTITY_TYPES,
        workspace_id__isnull=False,
        issue_id__isnull=True,
        draft_issue_id__isnull=True,
        comment_id__isnull=True,
        page_id__isnull=True,
        is_uploaded=True,
        created_at__lt=cutoff,
    )


def _bounded():
    with connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
        cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")


def _candidates(now, limit):
    """Up to ``limit`` candidates after the stored cursor, wrapping around."""
    cursor_id = cache.get(CURSOR_KEY)
    rows = unbound_images(now).order_by("id").values_list("id", "workspace_id", "asset", "created_at")
    taken = list(rows.filter(id__gt=cursor_id)[:limit]) if cursor_id else []
    if len(taken) < limit:
        seen = {row[0] for row in taken}
        taken += [row for row in rows[:limit] if row[0] not in seen][: limit - len(taken)]
    return taken


def sweep_unbound_images(mode=None, now=None, batch_size=SWEEP_BATCH_SIZE, max_candidates=SWEEP_MAX_CANDIDATES):
    """Run the sweep once. Returns ``{"mode", "candidates", "unreferenced",
    "deleted"}``, or ``{"mode", "skipped": True}`` while another run holds the
    lock."""
    mode = mode or settings.UNBOUND_IMAGE_SWEEP
    result = {"mode": mode, "candidates": 0, "unreferenced": 0, "deleted": 0}
    if mode == SWEEP_OFF:
        return result
    if mode not in SWEEP_MODES:
        raise UnboundImageSweepError(f"unknown sweep mode {mode!r}")
    if not cache.add(RUN_LOCK_KEY, "1", RUN_LOCK_TTL):
        log.info("assets:unbound-sweep-skipped another run is in progress")
        return {"mode": mode, "skipped": True}
    try:
        now = now or timezone.now()
        candidates = _candidates(now, max_candidates)
        result["candidates"] = len(candidates)
        for start in range(0, len(candidates), batch_size):
            batch = candidates[start : start + batch_size]
            try:
                _sweep_batch(batch, mode, now, result)
            except OperationalError as error:
                # A statement or lock timeout: the batch is rolled back and
                # passed over, so one slow batch cannot stall every run.
                if getattr(error.__cause__, "sqlstate", None) not in TIMEOUT_SQLSTATES:
                    raise
                log.error(
                    "assets:unbound-sweep-batch-failed %s; rows rolled back, stored objects may already be deleted: %s",
                    error.__class__.__name__,
                    ", ".join(str(row[0]) for row in batch),
                )
            cache.set(CURSOR_KEY, str(batch[-1][0]), None)
        if len(candidates) < max_candidates:
            cache.delete(CURSOR_KEY)
        log.info(
            "assets:unbound-sweep mode %s candidates %d unreferenced %d deleted %d",
            mode,
            result["candidates"],
            result["unreferenced"],
            result["deleted"],
        )
        return result
    finally:
        cache.delete(RUN_LOCK_KEY)


def _sweep_batch(batch, mode, now, result):
    with transaction.atomic():
        _bounded()
        embedded = referenced_ids({row[0]: row[1] for row in batch})
    loose = [row for row in batch if str(row[0]) not in embedded]
    result["unreferenced"] += len(loose)
    if mode == SWEEP_DRY_RUN:
        for asset_id, workspace_id, key, created_at in loose:
            log.info(
                "assets:unbound-sweep-candidate id %s key %s workspace %s age %d days (dry run, kept)",
                asset_id,
                key,
                workspace_id,
                (now - created_at).days,
            )
    elif loose:
        result["deleted"] += _delete([row[0] for row in loose], now)


def _delete(asset_ids, now):
    """Delete the given unbound images that are still unbound and unreferenced."""
    with transaction.atomic():
        _bounded()
        locked = list(
            unbound_images(now)
            .filter(id__in=asset_ids)
            .select_for_update(skip_locked=True)
            .values_list("id", "workspace_id", "asset")
        )
        if not locked:
            return 0
        # Searched again for exactly these rows, under their lock: a
        # description committed since the first search counts.
        embedded = referenced_ids({asset_id: workspace_id for asset_id, workspace_id, _ in locked})
        final = [(asset_id, key) for asset_id, _, key in locked if str(asset_id) not in embedded]
        if not final:
            return 0
        ids = [asset_id for asset_id, _ in final]
        keys = sorted(
            {
                key
                for _, key in final
                if key and not FileAsset.all_objects.filter(asset=key).exclude(id__in=ids).exists()
            }
        )
        if keys and not S3Storage().delete_files(keys):
            raise UnboundImageSweepError("Could not delete unbound images")
        FileAsset.all_objects.filter(id__in=ids).delete()
        for asset_id, key in final:
            log.info("assets:unbound-swept id %s key %s", asset_id, key)
    return len(final)
