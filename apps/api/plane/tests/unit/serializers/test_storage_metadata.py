# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""API responses never carry the internal ``storage_metadata`` keys (FORK.md row 239)."""

import ast
from pathlib import Path

import pytest

from plane.api.serializers.asset import FileAssetSerializer as ApiFileAssetSerializer
from plane.app.serializers.asset import FileAssetSerializer as AppFileAssetSerializer
from plane.app.serializers.issue import IssueAttachmentSerializer as AppIssueAttachmentSerializer
from plane.db.models import FileAsset
from plane.space.serializer.issue import IssueAttachmentSerializer as SpaceIssueAttachmentSerializer
from plane.utils.file_asset_metadata import INTERNAL_STORAGE_METADATA_KEYS

PUBLIC = {"ContentType": "image/png", "ContentLength": 100, "ETag": '"etag"', "ValidationVersion": 1}
INTERNAL = {"CopyTaskId": "task-1", "ValidationSource": "validated-description-copy", "RetiredBy": "description-copy"}

SERIALIZERS = [
    AppFileAssetSerializer,
    AppIssueAttachmentSerializer,
    ApiFileAssetSerializer,
    SpaceIssueAttachmentSerializer,
]


@pytest.mark.unit
def test_the_internal_keys_are_the_ones_the_server_writes():
    assert INTERNAL_STORAGE_METADATA_KEYS == set(INTERNAL)


@pytest.mark.unit
@pytest.mark.django_db
@pytest.mark.parametrize("serializer_class", SERIALIZERS, ids=lambda cls: f"{cls.__module__}.{cls.__name__}")
def test_a_serialized_asset_has_no_internal_storage_metadata(serializer_class, workspace):
    asset = FileAsset.objects.create(
        workspace=workspace,
        asset=f"{workspace.id}/copy.png",
        attributes={"name": "copy.png", "type": "image/png", "size": 100},
        size=100,
        entity_type="PAGE_DESCRIPTION",
        storage_metadata={**PUBLIC, **INTERNAL},
    )

    data = serializer_class(asset).data

    assert data["storage_metadata"] == PUBLIC


@pytest.mark.unit
def test_every_serializer_that_can_output_storage_metadata_is_covered():
    """A new ``FileAsset`` serializer with ``__all__`` (or naming the field)
    must use ``PublicStorageMetadataField`` and be listed above."""
    root = Path(__file__).resolve().parents[3]
    found = set()
    for path in root.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            meta = next((n for n in node.body if isinstance(n, ast.ClassDef) and n.name == "Meta"), None)
            if meta is None:
                continue
            assigns = {
                target.id: statement.value
                for statement in meta.body
                if isinstance(statement, ast.Assign)
                for target in statement.targets
                if isinstance(target, ast.Name)
            }
            model = assigns.get("model")
            if not (isinstance(model, ast.Name) and model.id == "FileAsset"):
                continue
            fields = assigns.get("fields")
            exposes = (isinstance(fields, ast.Constant) and fields.value == "__all__") or (
                isinstance(fields, ast.List)
                and any(isinstance(item, ast.Constant) and item.value == "storage_metadata" for item in fields.elts)
            )
            if exposes:
                module = ".".join(path.relative_to(root.parent).with_suffix("").parts)
                found.add(f"{module}.{node.name}")
    assert found == {f"{cls.__module__}.{cls.__name__}" for cls in SERIALIZERS}
