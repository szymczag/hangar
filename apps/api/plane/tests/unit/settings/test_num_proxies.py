# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Unit tests for the optional NUM_PROXIES setting (FORK.md row 220)."""

import importlib

import pytest
from django.core.exceptions import ImproperlyConfigured

from plane.settings import common


@pytest.fixture
def load_rest_framework(monkeypatch):
    """Re-execute settings/common.py with NUM_PROXIES set to ``value`` (None = unset)."""

    def _load(value):
        if value is None:
            monkeypatch.delenv("NUM_PROXIES", raising=False)
        else:
            monkeypatch.setenv("NUM_PROXIES", value)
        return importlib.reload(common).REST_FRAMEWORK

    yield _load
    monkeypatch.undo()
    importlib.reload(common)


@pytest.mark.unit
class TestNumProxiesSetting:
    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_unset_or_empty_keeps_drf_default(self, load_rest_framework, value):
        assert "NUM_PROXIES" not in load_rest_framework(value)

    @pytest.mark.parametrize("value, expected", [("0", 0), ("1", 1), (" 2 ", 2), ("10", 10), ("01", 1)])
    def test_an_integer_from_zero_to_ten_is_applied(self, load_rest_framework, value, expected):
        assert load_rest_framework(value)["NUM_PROXIES"] == expected

    @pytest.mark.parametrize("value", ["11", "100", "-1", "+1", "1.0", "one", "1_0", "١", "9" * 5000])
    def test_anything_else_stops_startup(self, load_rest_framework, value):
        with pytest.raises(ImproperlyConfigured, match="NUM_PROXIES"):
            load_rest_framework(value)
