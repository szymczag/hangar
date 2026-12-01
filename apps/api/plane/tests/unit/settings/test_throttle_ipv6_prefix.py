# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""THROTTLE_IPV6_PREFIX: the IPv6 prefix per-address budgets key on (FORK.md row 227)."""

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from plane.settings.common import _ipv6_prefix_setting

pytestmark = pytest.mark.unit

NAME = "HANGAR_TEST_IPV6_PREFIX"


def _read(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(NAME, raising=False)
    else:
        monkeypatch.setenv(NAME, value)
    return _ipv6_prefix_setting(NAME, 64)


class TestThrottleIpv6Prefix:
    def test_the_default_is_64(self):
        assert settings.THROTTLE_IPV6_PREFIX == 64

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_unset_or_empty_gives_the_default(self, monkeypatch, value):
        assert _read(monkeypatch, value) == 64

    @pytest.mark.parametrize("value, expected", [("48", 48), (" 56 ", 56), ("63", 63), ("064", 64), ("128", 128)])
    def test_an_integer_from_32_to_128_is_applied(self, monkeypatch, value, expected):
        assert _read(monkeypatch, value) == expected

    @pytest.mark.parametrize(
        "value", ["0", "31", "32", "47", "129", "1000", "-64", "+64", "64.0", "sixty", "6_4", "٦٤", "/64", "9" * 5000]
    )
    def test_anything_else_stops_startup(self, monkeypatch, value):
        with pytest.raises(ImproperlyConfigured, match=f"{NAME} must be empty or an integer from 48 to 128"):
            _read(monkeypatch, value)
