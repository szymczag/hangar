# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The API activity log records only requests an API key authenticated.

An ``X-Api-Key`` header alone writes no row: the key has to be accepted by
``APIKeyAuthentication``. A key that does not authenticate, and a key sent to
a session-authenticated app route, leave the table untouched.
"""

from unittest import mock

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.logger_task import log_to_postgres
from plane.db.models import APIActivityLog

USERS_ME_URL = "/api/v1/users/me/"


@pytest.fixture(autouse=True)
def _rows_written_inline(db):
    with mock.patch("plane.middleware.logger.process_logs") as task:
        task.delay.side_effect = lambda log_data: log_to_postgres(log_data)
        yield


@pytest.mark.contract
@pytest.mark.django_db
class TestAPIActivityLogAuthentication:
    def test_an_authenticated_key_writes_one_row(self, api_key_client):
        response = api_key_client.get(USERS_ME_URL)

        assert response.status_code == status.HTTP_200_OK
        assert APIActivityLog.objects.count() == 1
        assert APIActivityLog.objects.get().path == USERS_ME_URL

    @pytest.mark.parametrize("key", ["plane_api_unknown", "x" * 4000])
    def test_an_unknown_key_writes_nothing(self, key):
        client = APIClient()
        client.credentials(HTTP_X_API_KEY=key)

        response = client.get(USERS_ME_URL)

        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        assert APIActivityLog.objects.count() == 0

    def test_an_inactive_key_writes_nothing(self, api_key_client, api_token):
        api_token.is_active = False
        api_token.save(update_fields=["is_active"])

        response = api_key_client.get(USERS_ME_URL)

        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        assert APIActivityLog.objects.count() == 0

    def test_a_key_on_a_session_route_writes_nothing(self, session_client, api_token):
        session_client.credentials(HTTP_X_API_KEY=api_token.token)

        response = session_client.get("/api/users/me/")

        assert response.status_code == status.HTTP_200_OK
        assert APIActivityLog.objects.count() == 0

    def test_a_key_on_a_route_without_authentication_writes_nothing(self, api_token):
        client = APIClient()
        client.credentials(HTTP_X_API_KEY=api_token.token)

        client.get("/api/instances/")

        assert APIActivityLog.objects.count() == 0
