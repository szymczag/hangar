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


def meta_classes(source):
    """Each class in ``source`` with a ``Meta``: its name mapped to the name of
    the class whose ``Meta`` it inherits (``class Meta(Base.Meta):``, or None)
    and its own assignments."""
    found = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef):
            continue
        meta = next((n for n in node.body if isinstance(n, ast.ClassDef) and n.name == "Meta"), None)
        if meta is None:
            continue
        base = next(
            (
                b.value.id
                for b in meta.bases
                if isinstance(b, ast.Attribute) and b.attr == "Meta" and isinstance(b.value, ast.Name)
            ),
            None,
        )
        assigns = {
            target.id: statement.value
            for statement in meta.body
            if isinstance(statement, ast.Assign)
            for target in statement.targets
            if isinstance(target, ast.Name)
        }
        found.setdefault(node.name, []).append((base, assigns))
    return found


def _resolved(name, metas, seen=()):
    """Every ``Meta`` the class ``name`` can have, inherited assignments first
    and its own over them. A base defined more than once (same name in two
    modules) yields one ``Meta`` per definition."""
    if name in seen:
        return []
    resolved = []
    for base, assigns in metas.get(name, []):
        inherited = _resolved(base, metas, (*seen, name)) if base else []
        resolved += [{**parent, **assigns} for parent in inherited] or [assigns]
    return resolved


def _exposes(assigns):
    model = assigns.get("model")
    if not (isinstance(model, ast.Name) and model.id == "FileAsset"):
        return False
    if "exclude" in assigns:
        excluded = _names(assigns["exclude"])
        return excluded is None or "storage_metadata" not in excluded
    if "fields" in assigns:
        fields = assigns["fields"]
        if isinstance(fields, ast.Constant):
            return fields.value == "__all__"
        named = _names(fields)
        return named is None or "storage_metadata" in named
    return False


def exposing_serializers(source, metas=None):
    """Names of the ``FileAsset`` serializers in ``source`` whose ``Meta`` can
    output ``storage_metadata``: ``fields = "__all__"``, ``fields`` naming it
    (list or tuple), an ``exclude`` that does not name it, or a ``fields``
    that is not a literal (computed, so it may include it). A ``Meta`` that
    inherits another (``class Meta(Base.Meta):``) is read with the base's
    ``model``, ``fields`` and ``exclude``; ``metas`` holds the classes of
    other modules a base may come from."""
    own = meta_classes(source)
    every = {**(metas or {}), **own}
    return {name for name in own if any(_exposes(assigns) for assigns in _resolved(name, every))}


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
@pytest.mark.parametrize(
    "meta, exposes",
    [
        ("pass", True),
        ('fields = ["id", "storage_metadata"]', True),
        ('fields = ["id"]', False),
        ('exclude = ["storage_metadata"]', False),
        ("model = Issue", False),
    ],
)
def test_the_scan_reads_a_meta_that_inherits_its_model(meta, exposes):
    """``class Meta(Base.Meta):`` with no ``model =`` keeps the base's model
    and fields, whether the base is in the same module or another one."""
    base = 'class Base(BaseSerializer):\n    class Meta:\n        model = FileAsset\n        fields = "__all__"\n'
    child = f"class S(Base):\n    class Meta(Base.Meta):\n        {meta}\n"
    expected = {"S"} if exposes else set()
    assert exposing_serializers(base + child) - {"Base"} == expected
    assert exposing_serializers(child, meta_classes(base)) == expected


@pytest.mark.unit
def test_every_serializer_that_can_output_storage_metadata_is_covered():
    """A new ``FileAsset`` serializer that can output the field must use
    ``PublicStorageMetadataField`` and be listed above."""
    root = Path(__file__).resolve().parents[3]
    sources = {
        ".".join(path.relative_to(root.parent).with_suffix("").parts): path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
        if "tests" not in path.parts and "migrations" not in path.parts
    }
    metas = {}
    for source in sources.values():
        for name, definitions in meta_classes(source).items():
            metas.setdefault(name, []).extend(definitions)
    found = set()
    for module, source in sources.items():
        found |= {f"{module}.{name}" for name in exposing_serializers(source, metas)}
    assert found == {f"{cls.__module__}.{cls.__name__}" for cls in SERIALIZERS}
