# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Where stored text may embed an image, and the writer side of the sweep.

Fork (FORK.md row 243). The unbound-image sweep (``plane.utils.unbound_assets``)
deletes a description image bound to no record once nothing embeds it. This
module names the columns it searches and gives the models that hold
descriptions a ``save`` that holds the unbound images it embeds: in the
transaction of the save, each such asset row is locked ``FOR KEY SHARE``. The
sweep locks the rows it is about to delete ``FOR UPDATE SKIP LOCKED``, so it
passes over an image a save is embedding, and a save that starts while the
sweep holds the row waits for it.

Kept free of model imports: the models import it.
"""

import functools
import json
import re

from django.db import connection, transaction

# Every column with one of these names is searched, in any model.
REFERENCE_COLUMN_NAMES = frozenset(
    {"description_html", "description_json", "description_binary", "comment_html", "comment_json"}
)

# Other columns whose value becomes or is a rich-text description, by
# ``app_label.Model.field``. A checklist item's description is copied into the
# work item a Workshop template creates, so an image it embeds is a reference
# before that work item exists.
EXTRA_REFERENCE_FIELDS = frozenset(
    {
        "ext.WorkshopChecklistItem.description",
        "db.Sticky.description",
        "db.Project.description_text",
        "db.Module.description_text",
    }
)

# The kinds of image the create dialogs and the board upload before their
# record exists; only these are ever unbound and swept.
UNBOUND_IMAGE_ENTITY_TYPES = ("ISSUE_DESCRIPTION", "DRAFT_ISSUE_DESCRIPTION", "COMMENT_DESCRIPTION")

# A dashed UUID in lower case, as stored text is searched after ``lower()``.
UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID = re.compile(UUID_PATTERN)

# A description embeds a handful of images; a value with more ids than this
# is not held beyond the first ones (they stay protected by the sweep's
# search and re-check).
MAX_HELD_IDS = 1000

# A save reads at most this much of each value it holds; an id past it is
# protected by the sweep's search and re-check only.
MAX_SCANNED_CHARS = 1 << 20


def is_reference_field(model, field):
    """Whether ``field`` of ``model`` may hold an embedded image id."""
    label = f"{model._meta.app_label}.{model.__name__}.{field.name}"
    return field.name in REFERENCE_COLUMN_NAMES or label in EXTRA_REFERENCE_FIELDS


@functools.cache
def _reference_attnames(model):
    return tuple(field.attname for field in model._meta.concrete_fields if is_reference_field(model, field))


def uuid_tokens(value):
    """The dashed UUIDs in the first ``MAX_SCANNED_CHARS`` of a text, JSON or
    binary value, lower case."""
    if value is None:
        return set()
    if isinstance(value, memoryview):
        value = value[:MAX_SCANNED_CHARS].tobytes()
    if isinstance(value, (bytes, bytearray)):
        text = bytes(value[:MAX_SCANNED_CHARS]).decode("latin-1")
    elif isinstance(value, str):
        text = value[:MAX_SCANNED_CHARS]
    else:
        text = json.dumps(value, default=str)[:MAX_SCANNED_CHARS]
    return set(_UUID.findall(text.lower()))


def _value_tokens(model, values):
    """The ids that ``values`` (``{field name or attname: value}``) of
    ``model``'s reference fields embed, at most ``MAX_HELD_IDS``."""
    tokens = set()
    for field in model._meta.concrete_fields:
        if not is_reference_field(model, field):
            continue
        for name in (field.name, field.attname):
            if name in values:
                tokens |= uuid_tokens(values[name])
                break
        if len(tokens) >= MAX_HELD_IDS:
            break
    return set(sorted(tokens)[:MAX_HELD_IDS])


def _hold(tokens):
    """One ``FOR KEY SHARE`` query per ``MAX_HELD_IDS`` ids."""
    held = 0
    ordered = sorted(tokens)
    with connection.cursor() as cursor:
        for start in range(0, len(ordered), MAX_HELD_IDS):
            cursor.execute(
                "SELECT id FROM file_assets WHERE id = ANY(%s::uuid[]) AND entity_type = ANY(%s)"
                " AND issue_id IS NULL AND draft_issue_id IS NULL AND comment_id IS NULL AND page_id IS NULL"
                " FOR KEY SHARE",
                [ordered[start : start + MAX_HELD_IDS], list(UNBOUND_IMAGE_ENTITY_TYPES)],
            )
            held += len(cursor.fetchall())
    return held


def hold_embedded_values(model, values):
    """Lock ``FOR KEY SHARE`` the unbound images that ``values`` (``{field
    name: value}`` about to be written to ``model``) embed.

    For a queryset write (``QuerySet.update``), in the transaction of the
    write.
    """
    return _hold(_value_tokens(model, values))


def _changed_values(instance, update_fields=None):
    loaded = instance.__dict__.get("_loaded_references", {})
    values = {}
    for field in instance._meta.concrete_fields:
        if update_fields is not None and field.name not in update_fields and field.attname not in update_fields:
            continue
        # A deferred field is not loaded, and not written by this save.
        if field.attname not in instance.__dict__ or not is_reference_field(type(instance), field):
            continue
        value = instance.__dict__[field.attname]
        if field.attname in loaded and (value is loaded[field.attname] or value == loaded[field.attname]):
            continue
        values[field.attname] = value
    return values


def hold_embedded_unbound_images(instance, update_fields=None):
    """Lock ``FOR KEY SHARE`` the unbound images ``instance`` embeds.

    Must run in the transaction that saves ``instance``. Only the fields being
    saved are read, and of a row loaded from the database only those whose
    value differs from the one last loaded or saved: a save that leaves the
    description as it was reads none of it. A JSON value is compared by
    value, so a writer must assign a new value rather than change the loaded
    one in place.
    """
    values = _changed_values(instance, update_fields)
    return hold_embedded_values(type(instance), values) if values else 0


def hold_embedded_rows(rows):
    """Lock ``FOR KEY SHARE`` the unbound images a batch of rows embeds, in
    one query for the whole batch.

    For ``bulk_create`` and other writers that bypass ``save``: call it in the
    transaction of the write.
    """
    tokens = set()
    for row in rows:
        tokens |= _value_tokens(type(row), _changed_values(row))
    return _hold(tokens) if tokens else 0


def _remember(instance, attnames):
    """Record the values now stored for ``attnames`` as the loaded ones."""
    loaded = instance.__dict__.setdefault("_loaded_references", {})
    for attname in attnames:
        if attname in instance.__dict__:
            loaded[attname] = instance.__dict__[attname]


class HoldsEmbeddedUnboundImages:
    """Model mixin: ``save`` holds the unbound images the row embeds.

    Listed before the model base, so the model's own ``save`` runs first and
    the write itself happens inside this transaction. The reference values
    last loaded or saved are kept (``from_db``, ``refresh_from_db``, after a
    save), so a save holds only what it changes.
    """

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        _remember(instance, _reference_attnames(cls))
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        _remember(self, _reference_attnames(type(self)))

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        with transaction.atomic(using=kwargs.get("using")):
            hold_embedded_unbound_images(self, update_fields)
            super().save(*args, **kwargs)
        saved = _reference_attnames(type(self))
        if update_fields is not None:
            names = set(update_fields)
            saved = [
                field.attname
                for field in self._meta.concrete_fields
                if field.attname in saved and (field.name in names or field.attname in names)
            ]
        _remember(self, saved)
