# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The API's JSON request parser.

Rule: no request body reaches the recursive JSON decoder without a nesting
check first. A body nested deeper than MAX_REQUEST_JSON_DEPTH is refused with
400 before it is decoded (see plane.utils.json_depth for why); the response
body carries ``"error_code": "json_too_deep"`` so a client can tell it from a
malformed body.
"""

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser, get_encoding
from rest_framework.utils import json

from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH, json_depth_exceeds


JSON_TOO_DEEP = "json_too_deep"


class JSONTooDeep(ParseError):
    """400 for a JSON body nested deeper than the limit, with its own ``error_code`` in the body."""

    default_code = JSON_TOO_DEEP

    def __init__(self, max_depth):
        super().__init__(
            {"error_code": JSON_TOO_DEEP, "detail": f"JSON parse error - nested deeper than {max_depth} levels"}
        )


class DepthLimitedJSONParser(JSONParser):
    """DRF's JSONParser, refusing a body nested deeper than ``max_depth`` before decoding it.

    Error details are fixed text: the decoder's message is not returned to the client.
    """

    max_depth = MAX_REQUEST_JSON_DEPTH

    def parse(self, stream, media_type=None, parser_context=None):
        parser_context = parser_context or {}
        encoding = get_encoding(parser_context)
        try:
            text = stream.read().decode(encoding)
        except UnicodeDecodeError as exc:
            raise ParseError("JSON parse error - the body is not valid in its charset") from exc
        if json_depth_exceeds(text, self.max_depth):
            raise JSONTooDeep(self.max_depth)
        try:
            parse_constant = json.strict_constant if self.strict else None
            return json.loads(text, parse_constant=parse_constant)
        except ValueError as exc:
            raise ParseError("JSON parse error - the body is not valid JSON") from exc
