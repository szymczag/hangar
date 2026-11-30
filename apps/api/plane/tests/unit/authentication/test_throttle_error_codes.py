# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The 429 body tells an upload larger than the whole budget from a wait.

A missing Retry-After is not a reliable signal on its own (a proxy's 429, a
stripped header, a wait DRF could not compute), so the client reads the code.
"""

import pytest
from rest_framework.exceptions import Throttled

from plane.authentication.adapter.exception import auth_exception_handler
from plane.throttles.asset import UploadExceedsBudget

pytestmark = pytest.mark.unit


def test_an_upload_larger_than_the_budget_has_its_own_code_and_no_wait():
    response = auth_exception_handler(UploadExceedsBudget(), {})
    assert response.status_code == 429
    assert response.data == {"error_code": 5901, "error_message": "UPLOAD_EXCEEDS_BUDGET"}
    assert "Retry-After" not in response


def test_any_other_throttle_keeps_the_rate_limit_code_and_its_wait():
    response = auth_exception_handler(Throttled(wait=7), {})
    assert response.status_code == 429
    assert response.data == {"error_code": 5900, "error_message": "RATE_LIMIT_EXCEEDED"}
    assert response["Retry-After"] == "7"


def test_a_throttle_without_a_wait_is_not_mistaken_for_an_oversized_upload():
    response = auth_exception_handler(Throttled(wait=None), {})
    assert response.data["error_message"] == "RATE_LIMIT_EXCEEDED"
    assert "Retry-After" not in response
