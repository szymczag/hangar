# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Serializer JSON fields check nesting before decoding a form or multipart value."""

import ast
import importlib
import json
import pkgutil
import sys
from pathlib import Path

import pytest
from django.contrib.postgres.fields import HStoreField as ModelHStoreField
from django.db import models
from django.http import QueryDict
from rest_framework import serializers
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

import plane
from plane.app.serializers import StickySerializer
from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH
from plane.utils.parsers import DepthLimitedJSONParser
from plane.utils.serializer_fields import DepthLimitedJSONField

PLANE_ROOT = Path(plane.__file__).resolve().parent


def nested(levels):
    return "[" * levels + "]" * levels


def no_decoding(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("an over-deep value must not be decoded")

    monkeypatch.setattr(json, "loads", fail)


def form_data(**values):
    data = QueryDict(mutable=True)
    for key, value in values.items():
        data[key] = value
    return data


def bound(field):
    field.bind("value", parent=None)
    return field


def request_data(fmt, **values):
    factory = APIRequestFactory()
    wsgi_request = factory.post("/", values, format=fmt)
    request = Request(wsgi_request, parsers=[DepthLimitedJSONParser(), FormParser(), MultiPartParser()])
    return request.data


@pytest.mark.unit
class TestDepthLimitedJSONField:
    def test_form_value_at_the_limit_decodes(self):
        field = bound(DepthLimitedJSONField())
        assert field.run_validation(field.get_value(form_data(value=nested(MAX_REQUEST_JSON_DEPTH)))) == json.loads(
            nested(MAX_REQUEST_JSON_DEPTH)
        )

    @pytest.mark.parametrize("value", [nested(MAX_REQUEST_JSON_DEPTH + 1), "[" * 100_000])
    def test_form_value_over_the_limit_is_refused_before_decoding(self, monkeypatch, value):
        field = bound(DepthLimitedJSONField())
        submitted = field.get_value(form_data(value=value))
        no_decoding(monkeypatch)
        with pytest.raises(serializers.ValidationError) as raised:
            field.run_validation(submitted)
        assert raised.value.detail[0].code == "json_too_deep"

    @pytest.mark.parametrize("value", [nested(MAX_REQUEST_JSON_DEPTH + 1).encode(), nested(300).encode("utf-16")])
    def test_binary_field_checks_the_decoded_text(self, monkeypatch, value):
        field = DepthLimitedJSONField(binary=True)
        no_decoding(monkeypatch)
        with pytest.raises(serializers.ValidationError) as raised:
            field.run_validation(value)
        assert raised.value.detail[0].code == "json_too_deep"

    def test_binary_field_decodes_bytes_as_json_does(self):
        assert DepthLimitedJSONField(binary=True).run_validation('{"a": [1]}'.encode("utf-16")) == {"a": [1]}

    def test_json_body_values_are_already_decoded(self):
        # A value from a JSON body was decoded (and depth-checked) by the parser.
        assert DepthLimitedJSONField().run_validation("[[[") == "[[["


@pytest.mark.unit
class TestRealSerializerWithFormAndMultipart:
    @pytest.mark.parametrize("fmt", ["multipart", "form"])
    def test_model_json_field_over_the_limit_is_refused(self, monkeypatch, fmt):
        data = (
            request_data("multipart", description=nested(MAX_REQUEST_JSON_DEPTH + 1))
            if fmt == "multipart"
            else form_data(description=nested(MAX_REQUEST_JSON_DEPTH + 1))
        )
        serializer = StickySerializer(data=data)
        assert isinstance(serializer.fields["description"], DepthLimitedJSONField)
        no_decoding(monkeypatch)
        assert not serializer.is_valid()
        assert serializer.errors["description"][0].code == "json_too_deep"

    def test_model_json_field_from_a_multipart_body_decodes(self):
        serializer = StickySerializer(data=request_data("multipart", description='{"blocks": [[1, 2]]}'))
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["description"] == {"blocks": [[1, 2]]}


@pytest.mark.unit
class TestOtherFieldsDoNotDecodeJSON:
    @pytest.mark.parametrize(
        "field",
        [serializers.DictField(), serializers.ListField(), serializers.HStoreField()],
        ids=["dict", "list", "hstore"],
    )
    def test_strings_are_not_decoded(self, monkeypatch, field):
        no_decoding(monkeypatch)
        with pytest.raises(serializers.ValidationError):
            field.run_validation("[" * 100_000)

    def test_model_hstore_maps_to_a_field_that_does_not_decode(self):
        assert issubclass(serializers.ModelSerializer.serializer_field_mapping[ModelHStoreField], serializers.DictField)


# Top-level modules of plane that start or configure a process instead of defining code.
NOT_WALKED = {"settings", "asgi", "wsgi", "gunicorn_worker"}
# Names under which a module can expose DRF's unbounded JSONField.
DRF_FIELD_MODULES = {"rest_framework.serializers", "rest_framework.fields"}


def _serializer_classes(root=PLANE_ROOT, prefix="plane."):
    """Every serializer class defined under ``root``, found by importing all of its modules first.

    Importing only modules named ``serializer...`` would miss a serializer defined in a view, a
    task or a utility module; it would never be registered as a subclass. The modules of tests,
    migrations and the process entry points in ``NOT_WALKED`` are not imported, but
    ``walk_packages`` still imports each of their packages' ``__init__`` to look inside. Any
    other module that fails to import fails the test instead of being left out.
    """
    for module in pkgutil.walk_packages([str(root)], prefix=prefix):
        parts = module.name[len(prefix) :].split(".")
        if "tests" in parts or "migrations" in parts or parts[0] in NOT_WALKED:
            continue
        importlib.import_module(module.name)

    found, pending = set(), [serializers.BaseSerializer]
    while pending:
        cls = pending.pop()
        for sub in cls.__subclasses__():
            if sub not in found:
                found.add(sub)
                pending.append(sub)
    return sorted(
        (cls for cls in found if cls.__module__.startswith(prefix) and "tests" not in cls.__module__.split(".")),
        key=lambda cls: f"{cls.__module__}.{cls.__qualname__}",
    )


def _unbounded(field):
    """JSON fields under ``field`` (itself included) that decode without the depth check."""
    if isinstance(field, serializers.JSONField) and not isinstance(field, DepthLimitedJSONField):
        yield field
    for child in (getattr(field, "child", None), getattr(field, "child_relation", None)):
        if isinstance(child, serializers.Field):
            yield from _unbounded(child)


def _unbounded_fields(classes):
    """(number of classes whose fields were built, names of unbounded JSON fields) for ``classes``."""
    checked, offenders = 0, []
    for cls in classes:
        for name, field in getattr(cls, "_declared_fields", {}).items():
            offenders += [f"{cls.__module__}.{cls.__qualname__}.{name}" for _ in _unbounded(field)]
        try:
            fields = cls().fields
        except Exception:
            # Some serializers need a request or instance to build fields;
            # their declared fields and the mapping are checked separately.
            continue
        if not hasattr(fields, "items"):
            # A class attribute named ``fields`` hides the property.
            continue
        checked += 1
        for name, field in fields.items():
            offenders += [f"{cls.__module__}.{cls.__qualname__}.{name}" for _ in _unbounded(field)]
    return checked, offenders


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


def _unbounded_constructions(source, filename="<source>"):
    """Lines of ``source`` that construct, subclass or import DRF's unbounded ``JSONField``.

    The field is reached through ``serializers`` or any name the module binds to
    ``rest_framework.serializers`` or ``rest_framework.fields`` (``from rest_framework import
    fields``, ``... as drf``, ``import rest_framework.fields as f``), or through the full dotted path.
    """
    tree = ast.parse(source, filename)
    modules = {"serializers", *DRF_FIELD_MODULES}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "rest_framework":
            modules |= {
                alias.asname or alias.name
                for alias in node.names
                if f"rest_framework.{alias.name}" in DRF_FIELD_MODULES
            }
        elif isinstance(node, ast.Import):
            modules |= {alias.asname for alias in node.names if alias.asname and alias.name in DRF_FIELD_MODULES}
    lines = []
    for node in ast.walk(tree):
        # X.JSONField(...) or class Y(X.JSONField)
        used = [node.func] if isinstance(node, ast.Call) else node.bases if isinstance(node, ast.ClassDef) else []
        if isinstance(node, ast.ClassDef) and node.name == DepthLimitedJSONField.__name__:
            used = []  # the bounded field itself
        if any(
            isinstance(item, ast.Attribute) and item.attr == "JSONField" and _dotted(item.value) in modules
            for item in used
        ):
            lines.append(node.lineno)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("rest_framework"):
            lines += [node.lineno for alias in node.names if alias.name == "JSONField"]
    return lines


@pytest.mark.unit
class TestEverySerializerJSONFieldIsBounded:
    def test_model_json_fields_map_to_the_bounded_field(self):
        classes = [cls for cls in _serializer_classes() if issubclass(cls, serializers.ModelSerializer)]
        assert len(classes) > 100
        overridden = [
            cls for cls in classes if cls.serializer_field_mapping[models.JSONField] is not DepthLimitedJSONField
        ]
        assert overridden == []

    def test_declared_and_generated_fields(self):
        checked, offenders = _unbounded_fields(_serializer_classes())
        assert offenders == []
        assert checked > 100

    def test_no_source_constructs_the_unbounded_field(self):
        offenders = []
        for path in PLANE_ROOT.rglob("*.py"):
            if "tests" in path.parts or "migrations" in path.parts:
                continue
            relative = path.relative_to(PLANE_ROOT)
            offenders += [f"{relative}:{line}" for line in _unbounded_constructions(path.read_text(), str(path))]
        assert offenders == []


VIEW_WITH_SERIALIZER = """
from rest_framework import serializers


class ThingSerializer(serializers.Serializer):
    data = serializers.JSONField()
"""


@pytest.mark.unit
class TestTheGuardsReachEverySerializer:
    def test_a_serializer_in_a_views_module_is_found(self, tmp_path, monkeypatch):
        package = tmp_path / "walkcheck"
        for directory in (package, package / "views", package / "tests"):
            directory.mkdir()
            (directory / "__init__.py").write_text("")
        (package / "views" / "thing.py").write_text(VIEW_WITH_SERIALIZER)
        (package / "tests" / "test_thing.py").write_text(VIEW_WITH_SERIALIZER)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            classes = _serializer_classes(package, "walkcheck.")
            assert [f"{cls.__module__}.{cls.__qualname__}" for cls in classes] == [
                "walkcheck.views.thing.ThingSerializer"
            ]
            assert _unbounded_fields(classes) == (1, ["walkcheck.views.thing.ThingSerializer.data"] * 2)
        finally:
            for name in [name for name in sys.modules if name.split(".")[0] == "walkcheck"]:
                del sys.modules[name]

    @pytest.mark.parametrize(
        "source",
        [
            "from rest_framework import serializers\nfield = serializers.JSONField()\n",
            "from rest_framework import fields\nfield = fields.JSONField()\n",
            "from rest_framework import serializers as drf\nclass Data(drf.JSONField):\n    pass\n",
            "import rest_framework.fields as f\nfield = f.JSONField()\n",
            "import rest_framework\nfield = rest_framework.serializers.JSONField()\n",
            "from rest_framework.fields import JSONField\n",
            "from rest_framework.serializers import JSONField as Field\n",
        ],
    )
    def test_the_source_scan_finds_each_form(self, source):
        assert _unbounded_constructions(source)

    @pytest.mark.parametrize(
        "source",
        [
            "from django.db import models\nfield = models.JSONField()\n",
            "from django.db.models import fields\nfield = fields.JSONField()\n",
            "from plane.utils.serializer_fields import DepthLimitedJSONField\nfield = DepthLimitedJSONField()\n",
            "from rest_framework import serializers\nclass DepthLimitedJSONField(serializers.JSONField):\n    pass\n",
        ],
    )
    def test_the_source_scan_accepts_other_json_fields(self, source):
        assert not _unbounded_constructions(source)
