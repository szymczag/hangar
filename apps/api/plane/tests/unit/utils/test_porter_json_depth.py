# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Import formatters decode JSON cells and documents with the nesting limit.

A CSV or XLSX cell holding JSON nested deeper than MAX_REQUEST_JSON_DEPTH stays
text, as a malformed cell does; a JSON document that deep is refused with
JSONTooDeepError, a ValueError like a malformed document's error.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH, JSONTooDeepError
from plane.utils.porters.formatters import CSVFormatter, JSONFormatter, XLSXFormatter

AT_LIMIT = "[" * MAX_REQUEST_JSON_DEPTH + "]" * MAX_REQUEST_JSON_DEPTH
TOO_DEEP = "[" * (MAX_REQUEST_JSON_DEPTH + 1) + "]" * (MAX_REQUEST_JSON_DEPTH + 1)


def _csv(value):
    return CSVFormatter().decode(f'labels,name\n"{value}",x\n')[0]


def _xlsx(value):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["labels", "name"])
    sheet.append([value, "x"])
    buffer = BytesIO()
    workbook.save(buffer)
    return XLSXFormatter().decode(buffer.getvalue())[0]


@pytest.mark.unit
@pytest.mark.parametrize("decode", [_csv, _xlsx], ids=["csv", "xlsx"])
class TestJSONCells:
    def test_a_cell_nested_too_deep_stays_text(self, decode):
        row = decode(TOO_DEEP)
        assert row["labels"] == TOO_DEEP
        assert row["name"] == "x"

    def test_a_cell_at_the_limit_is_parsed(self, decode):
        assert isinstance(decode(AT_LIMIT)["labels"], list)

    def test_ordinary_cells_are_parsed(self, decode):
        assert decode('{""a"": [1, 2]}' if decode is _csv else '{"a": [1, 2]}')["labels"] == {"a": [1, 2]}
        assert decode("[1, 2]")["labels"] == [1, 2]

    def test_a_malformed_cell_stays_text(self, decode):
        assert decode("[1, 2")["labels"] == "[1, 2"


@pytest.mark.unit
class TestJSONDocument:
    def test_a_document_nested_too_deep_is_refused(self):
        with pytest.raises(JSONTooDeepError):
            JSONFormatter().decode(f'[{{"labels": {TOO_DEEP}}}]')

    def test_the_refusal_is_the_error_a_malformed_document_raises(self):
        assert issubclass(JSONTooDeepError, ValueError)
        with pytest.raises(ValueError):
            JSONFormatter().decode("[{")

    def test_an_ordinary_document_is_parsed(self):
        assert JSONFormatter().decode('[{"name": "x", "labels": ["a"]}]') == [{"name": "x", "labels": ["a"]}]
