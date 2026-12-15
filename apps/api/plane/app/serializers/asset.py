# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from .base import BaseSerializer
from plane.db.models import FileAsset
from plane.utils.file_asset_metadata import PublicStorageMetadataField


class FileAssetSerializer(BaseSerializer):
    storage_metadata = PublicStorageMetadataField()

    class Meta:
        model = FileAsset
        fields = "__all__"
        read_only_fields = [field.name for field in FileAsset._meta.fields]
