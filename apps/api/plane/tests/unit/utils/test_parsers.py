# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The API's JSON request parser refuses over-deep bodies before decoding them."""

import io
import json
from urllib.parse import urlencode

import pytest
from django.conf import settings
from rest_framework.exceptions import ParseError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.settings import api_settings
from rest_framework.test import APIRequestFactory

from plane.utils import parsers
from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH
from plane.utils.parsers import DepthLimitedJSONParser


def parse(body, encoding="utf-8"):
    return DepthLimitedJSONParser().parse(io.BytesIO(body), parser_context={"encoding": encoding})


def nested(levels):
    return "[" * levels + "]" * levels


@pytest.mark.unit
class TestDepthLimitedJSONParser:
    def test_is_the_default_json_parser_in_drf_order(self):
        assert settings.REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"] == (
            "plane.utils.parsers.DepthLimitedJSONParser",
            "rest_framework.parsers.FormParser",
            "rest_framework.parsers.MultiPartParser",
        )
        assert api_settings.DEFAULT_PARSER_CLASSES == [DepthLimitedJSONParser, FormParser, MultiPartParser]
        assert issubclass(DepthLimitedJSONParser, JSONParser)
        assert DepthLimitedJSONParser.media_type == "application/json"

    def test_accepts_a_body_at_the_limit(self):
        body = '{"a":' + nested(MAX_REQUEST_JSON_DEPTH - 1) + "}"
        assert parse(body.encode()) == json.loads(body)

    @pytest.mark.parametrize(
        "body",
        [nested(MAX_REQUEST_JSON_DEPTH + 1), "[" * 100_000, '{"a":' * 100_000],
        ids=["one-over", "unclosed", "objects"],
    )
    def test_refuses_a_deeper_body_before_decoding_it(self, monkeypatch, body):
        def fail(*args, **kwargs):
            raise AssertionError("an over-deep body must not be decoded")

        monkeypatch.setattr(parsers.json, "loads", fail)
        with pytest.raises(ParseError) as raised:
            parse(body.encode())
        assert raised.value.detail == {
            "error_code": "json_too_deep",
            "detail": f"JSON parse error - nested deeper than {MAX_REQUEST_JSON_DEPTH} levels",
        }
        assert raised.value.status_code == 400

    def test_brackets_inside_strings_do_not_count(self):
        body = json.dumps({"text": "[" * 10_000, "quote": '\\"' + "{" * 500})
        assert parse(body.encode()) == json.loads(body)

    def test_other_text_encodings_are_checked_after_decoding(self):
        assert parse(nested(3).encode("utf-16"), encoding="utf-16") == [[[]]]
        with pytest.raises(ParseError):
            parse(nested(MAX_REQUEST_JSON_DEPTH + 1).encode("utf-16"), encoding="utf-16")

    def test_keeps_drf_errors(self):
        with pytest.raises(ParseError, match="^JSON parse error - the body is not valid JSON$"):
            parse(b"{not json")
        with pytest.raises(ParseError, match="^JSON parse error - the body is not valid in its charset$"):
            parse(b"\xff\xfe\xfd")
        with pytest.raises(ParseError, match="^JSON parse error - the body is not valid JSON$"):
            parse(b'{"a": NaN}')
        with pytest.raises(ParseError, match="Unsupported charset"):
            parse(b"{}", encoding="bz2_codec")


@pytest.mark.unit
class TestOtherParsersAreUnaffected:
    factory = APIRequestFactory()

    def request(self, django_request):
        return Request(django_request, parsers=[parser() for parser in api_settings.DEFAULT_PARSER_CLASSES])

    def test_form_body_with_brackets(self):
        value = "[" * 10_000
        request = self.request(
            self.factory.post("/", urlencode({"name": value}), content_type="application/x-www-form-urlencoded")
        )
        assert request.data["name"] == value

    def test_multipart_body_with_brackets(self):
        value = "{" * 10_000
        upload = io.BytesIO(b"[" * 10_000)
        upload.name = "data.json"
        request = self.request(self.factory.post("/", {"config": value, "file": upload}, format="multipart"))
        assert request.data["config"] == value
        assert request.data["file"].read() == b"[" * 10_000

    def test_json_body_through_a_request(self):
        request = self.request(self.factory.post("/", {"a": [1, {"b": 2}]}, format="json"))
        assert request.data == {"a": [1, {"b": 2}]}
        deep = self.request(self.factory.post("/", nested(MAX_REQUEST_JSON_DEPTH + 1), content_type="application/json"))
        with pytest.raises(ParseError):
            _ = deep.data


@pytest.mark.unit
class TestComplexFilterParameter:
    def test_over_deep_filter_is_invalid_json(self, monkeypatch):
        from rest_framework.exceptions import ValidationError

        from plane.utils.filters import filter_backend

        def fail(*args, **kwargs):
            raise AssertionError("an over-deep filter must not be decoded")

        monkeypatch.setattr(json, "loads", fail)
        with pytest.raises(ValidationError) as raised:
            filter_backend.ComplexFilterBackend()._normalize_filter_data("[" * 100_000, "filter")
        assert raised.value.detail["code"] == "invalid_json"

    def test_filter_within_the_limit_decodes(self):
        from plane.utils.filters.filter_backend import ComplexFilterBackend

        raw = json.dumps({"and": [{"state_id__in": "a,b"}]})
        assert ComplexFilterBackend()._normalize_filter_data(raw, "filter") == {"and": [{"state_id__in": "a,b"}]}
