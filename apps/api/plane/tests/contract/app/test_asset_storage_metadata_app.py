# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A description copy read through the API shows no internal storage keys (FORK.md row 239)."""

import pytest
from rest_framework import status

from plane.db.models import FileAsset


@pytest.mark.contract
@pytest.mark.django_db
def test_the_legacy_asset_route_hides_the_copy_bookkeeping(session_client, workspace, create_user):
    asset = FileAsset(
        workspace=workspace,
        asset=f"{workspace.id}/0123abcd-copy.png",
        attributes={"name": "copy.png", "type": "image/png", "size": 100},
        size=100,
        entity_type=FileAsset.EntityTypeContext.WORKSPACE_LOGO,
        is_uploaded=True,
        storage_metadata={
            "ContentType": "image/png",
            "ContentLength": 100,
            "CopyTaskId": "task-1",
            "ValidationSource": "validated-description-copy",
        },
    )
    asset.save(created_by_id=create_user.id)

    response = session_client.get(f"/api/workspaces/file-assets/{workspace.id}/0123abcd-copy.png/")

    assert response.status_code == status.HTTP_200_OK
    metadata = response.json()["data"][0]["storage_metadata"]
    assert metadata == {"ContentType": "image/png", "ContentLength": 100}
