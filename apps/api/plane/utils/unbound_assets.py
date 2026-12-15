# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Sweep description images that were never bound and that nothing embeds.

Fork (FORK.md row 243). A create dialog uploads its images before the record
exists (``ISSUE_DESCRIPTION``, ``DRAFT_ISSUE_DESCRIPTION``), and the public
board uploads a comment image before the comment (``COMMENT_DESCRIPTION``).
Each is bound once its record is saved. One whose record never is stays
behind, bound to no work item, draft, comment or page. Such an image is swept
once it is older than ``UNBOUND_IMAGE_RETENTION`` and no stored text embeds
its id. Every place a description can be restored from counts:

- every model with a ``description_html``,
  ``description_json``, ``description_binary``, ``comment_html`` or ``comment_json`` column, found from the model
  registry, so a model added later is covered without a change here: work
  items, drafts, comments and their ``Description`` rows, pages, stickies;
- their history: page versions, work item description versions and
  description versions, which the editor restores from;
- soft-deleted rows of all of these: they are kept for
  ``HARD_DELETE_AFTER_DAYS`` so they can be recovered, and an image they embed
  stays with them; once ``hard_delete`` removes the row, the image is swept on
  the next run;
- collaborative documents: the live server stores the Yjs state
  (``description_binary``) together with its HTML, and the binary is searched
  as well, in case the two disagree. A document's unsaved state exists only
  in the live server's memory for its store debounce (seconds), far inside the
  retention period.

The search is a substring match of the canonical id in the image's own
workspace (an embed in another workspace never authorises a read). Unbound
images with a reference stay, whatever their age.
"""

import logging
from datetime import timedelta

from django.apps import apps
from django.db import connection, models, transaction
from django.utils import timezone

from plane.db.models import FileAsset
from plane.settings.storage import S3Storage

log = logging.getLogger(__name__)

UNBOUND_IMAGE_ENTITY_TYPES = (
    FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
    FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
    FileAsset.EntityTypeContext.COMMENT_DESCRIPTION,
)

# Long enough for a create dialog left open, or a comment left unsent, to be
# saved; the binding then claims the image as before.
UNBOUND_IMAGE_RETENTION = timedelta(days=30)

# Images examined per run; the next run continues with the rest.
SWEEP_BATCH_SIZE = 500

REFERENCE_COLUMN_NAMES = frozenset(
    {"description_html", "description_json", "description_binary", "comment_html", "comment_json"}
)


class UnboundImageSweepError(Exception):
    pass


def reference_columns():
    """``(model, field)`` for every stored column that may embed an image id."""
    columns = []
    for model in apps.get_models():
        if model._meta.proxy or not model._meta.managed:
            continue
        for field in model._meta.concrete_fields:
            if field.name in REFERENCE_COLUMN_NAMES and isinstance(
                field, (models.TextField, models.JSONField, models.BinaryField)
            ):
                columns.append((model, field))
    return columns


def _match(field, column):
    if isinstance(field, models.BinaryField):
        return f"position(convert_to(c.id, 'UTF8') in t.{column}) > 0"
    if isinstance(field, models.JSONField):
        return f"strpos(lower(t.{column}::text), c.id) > 0"
    return f"strpos(lower(t.{column}), c.id) > 0"


def referenced_ids(asset_ids, workspace_id):
    """The ids among ``asset_ids`` (canonical, lower case) that a stored text of
    ``workspace_id`` embeds, soft-deleted rows and history included."""
    remaining = {str(asset_id) for asset_id in asset_ids}
    found = set()
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        for model, field in reference_columns():
            if not remaining:
                break
            table = quote(model._meta.db_table)
            column = quote(field.column)
            scoped = any(f.name == "workspace" for f in model._meta.concrete_fields)
            where = [_match(field, column)]
            params = [sorted(remaining)]
            if scoped:
                where.insert(0, f"t.{quote(model._meta.get_field('workspace').column)} = %s")
                params.append(workspace_id)
            cursor.execute(
                f"SELECT c.id FROM unnest(%s::text[]) AS c(id) "  # noqa: S608 - names come from the model registry
                f"WHERE EXISTS (SELECT 1 FROM {table} t WHERE {' AND '.join(where)})",
                params,
            )
            hits = {row[0] for row in cursor.fetchall()}
            found |= hits
            remaining -= hits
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


def sweep_unbound_images(now=None, batch_size=SWEEP_BATCH_SIZE):
    """Delete unbound images nothing embeds, with their stored objects.

    Candidates are taken in batches of ``batch_size`` per workspace. Each batch
    is locked and re-read before anything is deleted, so an image bound
    meanwhile is kept. Stored objects are deleted first; when storage does not
    confirm, the batch rolls back and ``UnboundImageSweepError`` is raised, so
    every row of that batch stays for the retry. Returns the number of images
    deleted.
    """
    now = now or timezone.now()
    deleted = 0
    workspace_ids = unbound_images(now).order_by().values_list("workspace_id", flat=True).distinct()
    for workspace_id in list(workspace_ids):
        candidates = unbound_images(now).filter(workspace_id=workspace_id).order_by("id").values_list("id", flat=True)
        last = None
        while True:
            page = candidates.filter(id__gt=last) if last else candidates
            batch = [str(asset_id) for asset_id in page[:batch_size]]
            if not batch:
                break
            last = batch[-1]
            deleted += _sweep_batch(batch, workspace_id, now)
    return deleted


def _sweep_batch(asset_ids, workspace_id, now):
    with transaction.atomic():
        locked = list(
            unbound_images(now)
            .filter(id__in=asset_ids, workspace_id=workspace_id)
            .select_for_update(skip_locked=True)
            .only("id", "asset")
        )
        if not locked:
            return 0
        embedded = referenced_ids([asset.id for asset in locked], workspace_id)
        sweep = [asset for asset in locked if str(asset.id) not in embedded]
        if not sweep:
            return 0
        ids = [asset.id for asset in sweep]
        # An object another row names (a copy never shares one, but a legacy
        # row may) stays in storage; only the rows go.
        keys = sorted(
            {
                asset.asset.name
                for asset in sweep
                if asset.asset.name
                and not FileAsset.all_objects.filter(asset=asset.asset.name).exclude(id__in=ids).exists()
            }
        )
        if keys and not S3Storage().delete_files(keys):
            raise UnboundImageSweepError("Could not delete unbound images")
        FileAsset.all_objects.filter(id__in=ids).delete()
    log.info("assets:unbound-swept workspace %s deleted %d", workspace_id, len(ids))
    return len(ids)
