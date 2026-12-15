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


def is_reference_field(model, field):
    """Whether ``field`` of ``model`` may hold an embedded image id."""
    label = f"{model._meta.app_label}.{model.__name__}.{field.name}"
    return field.name in REFERENCE_COLUMN_NAMES or label in EXTRA_REFERENCE_FIELDS


def uuid_tokens(value):
    """The dashed UUIDs in a text, JSON or binary value, lower case."""
    if value is None:
        return set()
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        text = bytes(value).decode("latin-1")
    elif isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, default=str)
    return set(_UUID.findall(text.lower()))


def hold_embedded_unbound_images(instance, update_fields=None):
    """Lock ``FOR KEY SHARE`` the unbound images ``instance`` embeds.

    Must run in the transaction that saves ``instance``. Only the fields being
    saved are read.
    """
    tokens = set()
    for field in instance._meta.concrete_fields:
        if update_fields is not None and field.name not in update_fields and field.attname not in update_fields:
            continue
        if is_reference_field(type(instance), field):
            tokens |= uuid_tokens(getattr(instance, field.attname, None))
            if len(tokens) >= MAX_HELD_IDS:
                break
    if not tokens:
        return 0
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM file_assets WHERE id = ANY(%s::uuid[]) AND entity_type = ANY(%s)"
            " AND issue_id IS NULL AND draft_issue_id IS NULL AND comment_id IS NULL AND page_id IS NULL"
            " FOR KEY SHARE",
            [sorted(tokens)[:MAX_HELD_IDS], list(UNBOUND_IMAGE_ENTITY_TYPES)],
        )
        return len(cursor.fetchall())


class HoldsEmbeddedUnboundImages:
    """Model mixin: ``save`` holds the unbound images the row embeds.

    Listed before the model base, so the model's own ``save`` runs first and
    the write itself happens inside this transaction.
    """

    def save(self, *args, **kwargs):
        with transaction.atomic(using=kwargs.get("using")):
            hold_embedded_unbound_images(self, kwargs.get("update_fields"))
            super().save(*args, **kwargs)
