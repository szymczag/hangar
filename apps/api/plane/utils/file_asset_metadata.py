# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The part of an asset's ``storage_metadata`` that API responses carry.

Fork (FORK.md row 239). ``storage_metadata`` holds what storage reported for
the object (``ContentType``, ``ContentLength``, ``ETag`` and the like) and the
validation stamp, which clients may read. It also holds bookkeeping that only
the server acts on: which copy task made a description copy (``CopyTaskId``),
which validation produced the row (``ValidationSource``, part of the copy
acceptance check) and whether the asset was retired for good (``RetiredBy``).
Those keys never leave the server; every serializer that outputs
``storage_metadata`` uses ``PublicStorageMetadataField``.
"""

from plane.utils.file_asset_permissions import RETIRED_MARKER
from plane.utils.serializer_fields import DepthLimitedJSONField

INTERNAL_STORAGE_METADATA_KEYS = frozenset({"CopyTaskId", "ValidationSource", RETIRED_MARKER})


def public_storage_metadata(value):
    """``value`` without the internal keys; anything but a dict is returned as is."""
    if not isinstance(value, dict):
        return value
    return {key: item for key, item in value.items() if key not in INTERNAL_STORAGE_METADATA_KEYS}


class PublicStorageMetadataField(DepthLimitedJSONField):
    """Read-only ``storage_metadata`` without the internal keys."""

    def __init__(self, **kwargs):
        kwargs["read_only"] = True
        super().__init__(**kwargs)

    def to_representation(self, value):
        return super().to_representation(public_storage_metadata(value))
