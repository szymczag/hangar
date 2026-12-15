# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The User-Agent recorded on sign-in is a string, stripped and bounded.

The sign-in columns are NOT NULL, so a missing header is recorded as "".
"""

import pytest
from django.test import RequestFactory

from plane.utils.ip_address import MAX_USER_AGENT_LENGTH, get_user_agent

pytestmark = pytest.mark.unit


def _request(**meta):
    return RequestFactory().get("/", **meta)


def test_missing_header_is_empty():
    request = _request()
    request.META.pop("HTTP_USER_AGENT", None)

    assert get_user_agent(request) == ""


def test_header_is_stripped():
    assert get_user_agent(_request(HTTP_USER_AGENT="  Mozilla/5.0 test \t")) == "Mozilla/5.0 test"


def test_oversized_header_is_truncated():
    value = get_user_agent(_request(HTTP_USER_AGENT="x" * (MAX_USER_AGENT_LENGTH * 4)))

    assert value == "x" * MAX_USER_AGENT_LENGTH
