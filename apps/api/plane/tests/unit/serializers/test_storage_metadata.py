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


def _names(node):
    """The string items of a list or tuple literal, or None if it is not one."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return {item.value for item in node.elts if isinstance(item, ast.Constant)}
    return None


def exposing_serializers(source):
    """Names of the ``FileAsset`` serializers in ``source`` whose ``Meta`` can
    output ``storage_metadata``: ``fields = "__all__"``, ``fields`` naming it
    (list or tuple), an ``exclude`` that does not name it, or a ``fields``
    that is not a literal (computed, so it may include it)."""
    found = set()
    for node in ast.walk(ast.parse(source)):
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
        if "exclude" in assigns:
            excluded = _names(assigns["exclude"])
            exposes = excluded is None or "storage_metadata" not in excluded
        elif "fields" in assigns:
            fields = assigns["fields"]
            if isinstance(fields, ast.Constant):
                exposes = fields.value == "__all__"
            else:
                named = _names(fields)
                exposes = named is None or "storage_metadata" in named
        else:
            exposes = False
        if exposes:
            found.add(node.name)
    return found


@pytest.mark.unit
@pytest.mark.parametrize(
    "meta, exposes",
    [
        ('fields = "__all__"', True),
        ('fields = ["id", "storage_metadata"]', True),
        ('fields = ("id", "storage_metadata")', True),
        ('fields = ("id", "asset")', False),
        ('fields = ["id"]', False),
        ('exclude = ["asset"]', True),
        ('exclude = ("storage_metadata",)', False),
        ("fields = BASE_FIELDS + EXTRA", True),
    ],
)
def test_the_scan_reads_every_meta_form(meta, exposes):
    source = f"class S(BaseSerializer):\n    class Meta:\n        model = FileAsset\n        {meta}\n"
    assert exposing_serializers(source) == ({"S"} if exposes else set())


@pytest.mark.unit
def test_every_serializer_that_can_output_storage_metadata_is_covered():
    """A new ``FileAsset`` serializer that can output the field must use
    ``PublicStorageMetadataField`` and be listed above."""
    root = Path(__file__).resolve().parents[3]
    found = set()
    for path in root.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        module = ".".join(path.relative_to(root.parent).with_suffix("").parts)
        found |= {f"{module}.{name}" for name in exposing_serializers(path.read_text(encoding="utf-8"))}
    assert found == {f"{cls.__module__}.{cls.__name__}" for cls in SERIALIZERS}
