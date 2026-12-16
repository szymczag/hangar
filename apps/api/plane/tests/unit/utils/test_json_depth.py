# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The nesting-depth check run before untrusted JSON is decoded (plane.utils.json_depth)."""

import base64
import json
import random
import time

import pytest

from plane.utils.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    MAX_TOKEN_JSON_DEPTH,
    JSONTooDeepError,
    base64url_json_exceeds,
    decode_json_bytes,
    json_depth_exceeds,
    jwt_json_exceeds,
    loads,
)
from plane.utils.log_redaction import MAX_PARSE_BYTES, MAX_PARSE_DEPTH


def _depth(value):
    if isinstance(value, dict):
        return 1 + max((_depth(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(item) for item in value), default=0)
    return 0


_TRICKY_TEXT = ["[", "]", "{", "}", '"', "\\", '\\"', '\\\\"', "a", "\\u005b", "\\n"]


def _random_value(rng, depth):
    choice = rng.random()
    if depth <= 0 or choice < 0.3:
        return "".join(rng.choice(_TRICKY_TEXT) for _ in range(rng.randint(0, 6)))
    if choice < 0.65:
        return [_random_value(rng, depth - 1) for _ in range(rng.randint(0, 3))]
    return {
        "".join(rng.choice(_TRICKY_TEXT) for _ in range(rng.randint(0, 4))): _random_value(rng, depth - 1)
        for _ in range(rng.randint(0, 3))
    }


@pytest.mark.unit
class TestJsonDepthScan:
    @pytest.mark.parametrize(
        "text, depth",
        [
            ("", 0),
            ("1", 0),
            ("[]", 1),
            ('{"a":[{"b":[]}]}', 4),
            ('["[[[[", "{{{{"]', 1),
            ('["\\"[[[["]', 1),
            ('["\\\\", [[]]]', 3),
            ('["\\\\\\"[[", [1]]', 2),
            ('{"k\\"[": {"v": "]]]]\\\\"}}', 2),
        ],
    )
    def test_counts_only_brackets_outside_strings(self, text, depth):
        if text:
            json.loads(text)
        assert json_depth_exceeds(text, depth - 1) is (depth > 0)
        assert json_depth_exceeds(text, depth) is False

    def test_matches_the_parsed_depth_of_random_documents(self):
        rng = random.Random(248)
        for _ in range(3000):
            value = _random_value(rng, rng.randint(0, 8))
            for ensure_ascii in (True, False):
                text = json.dumps(value, ensure_ascii=ensure_ascii)
                depth = _depth(json.loads(text))
                for limit in (depth - 1, depth) if depth else (0,):
                    assert json_depth_exceeds(text, limit) is (depth > limit), (text, limit)
                for encoding in ("utf-8", "utf-16", "utf-16-le", "utf-32-be"):
                    decoded = decode_json_bytes(text.encode(encoding))
                    assert decoded == text
                    assert json_depth_exceeds(decoded, depth) is False

    @pytest.mark.parametrize(
        "text",
        [
            "[" * (MAX_PARSE_DEPTH + 1),
            "[" * (MAX_PARSE_DEPTH + 1) + "x",
            '"' + "]" * 5 + '"' + "[" * (MAX_PARSE_DEPTH + 1),
            "]" * 5 + "[" * (MAX_PARSE_DEPTH + 6),
            '\\"' + "[" * (MAX_PARSE_DEPTH + 1),
        ],
    )
    def test_malformed_text_is_never_undercounted(self, text):
        # The decoder stops at the first error; the scan must report at least
        # the nesting it would reach before that point.
        assert json_depth_exceeds(text, MAX_PARSE_DEPTH)

    def test_is_linear_on_large_inputs(self):
        wide = json.dumps([{"name": "[{" * 10, "items": list(range(10))} for _ in range(20_000)])
        deep = "[" * MAX_PARSE_BYTES
        started = time.monotonic()
        assert not json_depth_exceeds(wide)
        assert json_depth_exceeds(deep)
        assert time.monotonic() - started < 0.5


@pytest.mark.unit
class TestBoundedLoads:
    def test_decodes_up_to_the_limit(self):
        text = "[" * MAX_REQUEST_JSON_DEPTH + "]" * MAX_REQUEST_JSON_DEPTH
        assert _depth(loads(text)) == MAX_REQUEST_JSON_DEPTH

    def test_refuses_deeper_text_without_decoding_it(self, monkeypatch):
        def fail(*args, **kwargs):
            raise AssertionError("over-deep text must not be decoded")

        monkeypatch.setattr(json, "loads", fail)
        with pytest.raises(JSONTooDeepError) as raised:
            loads("[" * (MAX_REQUEST_JSON_DEPTH + 1))
        assert isinstance(raised.value, ValueError)
        assert str(raised.value) == f"JSON nested deeper than {MAX_REQUEST_JSON_DEPTH} levels"

    def test_custom_limit_and_keyword_arguments(self):
        assert loads('{"a": 1.5}', limit=1, parse_float=str) == {"a": "1.5"}
        with pytest.raises(JSONTooDeepError):
            loads('{"a": []}', limit=1)

    def test_limit_is_far_below_the_thread_stack_overflow(self):
        # The decoder overflows a 1 MiB thread stack at about 8,200 levels.
        assert MAX_PARSE_DEPTH < MAX_REQUEST_JSON_DEPTH <= 8_200 // 16


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.mark.unit
class TestBytesAreDecodedOnce:
    @pytest.mark.parametrize("content", [b"[]", bytearray(b"[]"), memoryview(b"[]"), None, 1])
    def test_scan_reads_str_only(self, content):
        with pytest.raises(TypeError):
            json_depth_exceeds(content)

    @pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "utf-16", "utf-32-le", "utf-32-be"])
    def test_wide_encodings_are_scanned_as_the_decoder_reads_them(self, monkeypatch, encoding):
        # A character whose UTF-16 or UTF-32 form holds the byte of a quote
        # must not hide the brackets after it.
        body = ('["\u2200\u2222\u5b22", ' + "[" * (MAX_REQUEST_JSON_DEPTH + 1)).encode(encoding)

        def fail(*args, **kwargs):
            raise AssertionError("over-deep text must not be decoded")

        monkeypatch.setattr(json, "loads", fail)
        with pytest.raises(JSONTooDeepError):
            loads(body)

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-be", "utf-32-le"])
    def test_bytes_decode_as_json_loads_decodes_them(self, encoding):
        value = {"text": '\u2200 [ { "', "items": [[1], {"a": None}]}
        assert loads(json.dumps(value).encode(encoding)) == json.loads(json.dumps(value).encode(encoding)) == value

    def test_undecodable_bytes_are_a_value_error(self):
        with pytest.raises(ValueError):
            loads(b'"\xff\xfe\xfd')

    def test_non_text_is_refused(self):
        with pytest.raises(TypeError):
            loads({"a": 1})


@pytest.mark.unit
class TestTokenSegments:
    def token(self, header, payload):
        return f"{_b64(header)}.{_b64(payload)}.c2ln"

    def test_ordinary_token(self):
        assert not jwt_json_exceeds(self.token(b'{"alg":"RS256","kid":"k"}', b'{"sub":"1","aud":["a"]}'))

    @pytest.mark.parametrize("segment", ["header", "payload"])
    def test_deep_header_or_payload(self, segment):
        deep = b'{"x":' + b"[" * 100_000 + b"]" * 100_000 + b"}"
        plain = b'{"alg":"RS256"}'
        token = self.token(deep, plain) if segment == "header" else self.token(plain, deep)
        assert jwt_json_exceeds(token)
        assert jwt_json_exceeds(token.encode())

    def test_wide_encoding_in_a_segment(self):
        assert base64url_json_exceeds(_b64(('["\u2200",' + "[" * MAX_TOKEN_JSON_DEPTH).encode("utf-16-le")))

    @pytest.mark.parametrize("token", [None, 5, "", "not-a-token", "%%%.***.x"])
    def test_values_the_library_refuses_itself(self, token):
        assert jwt_json_exceeds(token) is False
