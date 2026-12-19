# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A presented secret that is not ASCII, or not encodable at all, is refused, not an error."""

import pytest
from django.test import RequestFactory

from plane.authentication.utils.oauth_transaction import consume_oauth_transaction, start_oauth_transaction
from plane.utils.constant_time import secret_equals


@pytest.mark.unit
@pytest.mark.parametrize("presented", ["t\u00f6ken", "\ud800", "", None, 123, b"token"])
def test_anything_but_the_secret_does_not_match(presented):
    assert secret_equals(presented, "token") is False


@pytest.mark.unit
def test_the_secret_matches():
    assert secret_equals("token", "token") is True
    assert secret_equals("t\u00f6ken", "t\u00f6ken") is True


@pytest.mark.unit
def test_an_empty_secret_matches_nothing():
    assert secret_equals("", "") is False
    assert secret_equals("token", "") is False


@pytest.mark.unit
@pytest.mark.parametrize("state", ["st\u00e4te", "\ud800"])
def test_an_oauth_state_that_is_not_ascii_is_refused(state):
    request = RequestFactory().get("/")
    request.session = {}
    start_oauth_transaction(request, "provider_app", host="h", next_path="/")

    assert consume_oauth_transaction(request, "provider_app", state)[1] is False
