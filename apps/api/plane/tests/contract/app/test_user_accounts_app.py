# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Imported pytest fixtures are requested by parameter name, which F811 misreads as redefinition.
# ruff: noqa: F811

"""Contract tests for the connected accounts endpoint.

GET /api/users/me/accounts/
GET /api/users/me/accounts/<pk>/

Connected accounts are returned as an explicit allowlist of fields. Provider
tokens, provider metadata and the federated identity link are never returned,
for accounts created by the built-in OAuth providers and by OIDC sign-in.
"""

import pytest
from rest_framework import status

from plane.db.models import Account, User

# Fixtures and helpers of the OIDC sign-in contract; public_oidc_dns is autouse.
from plane.tests.contract.app.test_oidc_auth import (  # noqa: F401
    django_client,
    get_rsa_key,
    oidc_config,
    public_oidc_dns,
    run_callback,
    setup_instance,
)

LIST_URL = "/api/users/me/accounts/"
DETAIL_URL = "/api/users/me/accounts/{pk}/"

ALLOWED_FIELDS = {
    "id",
    "provider",
    "provider_account_id",
    "last_connected_at",
    "access_token_expired_at",
    "refresh_token_expired_at",
    "created_at",
    "updated_at",
}
FORBIDDEN_FIELDS = {"access_token", "refresh_token", "id_token", "metadata", "identity", "user"}


def _list_and_detail(client, account):
    list_response = client.get(LIST_URL)
    detail_response = client.get(DETAIL_URL.format(pk=account.pk))
    assert list_response.status_code == status.HTTP_200_OK
    assert detail_response.status_code == status.HTTP_200_OK
    assert len(list_response.json()) == 1
    return list_response.json()[0], detail_response.json()


@pytest.mark.contract
class TestAccountEndpoint:
    @pytest.mark.django_db
    def test_connected_accounts_are_an_allowlist(self, session_client, create_user):
        account = Account.objects.create(
            user=create_user,
            provider="github",
            provider_account_id="12345",
            access_token="provider-access-token",
            refresh_token="provider-refresh-token",
            id_token="provider-id-token",
            metadata={"login": "octo"},
        )

        for data in _list_and_detail(session_client, account):
            assert set(data) == ALLOWED_FIELDS
            assert data["id"] == str(account.pk)
            assert data["provider"] == "github"
            assert data["provider_account_id"] == "12345"
            assert not FORBIDDEN_FIELDS & set(data)

    @pytest.mark.django_db
    def test_oidc_account_tokens_are_not_returned(self, django_client, setup_instance, oidc_config):
        response = run_callback(
            django_client,
            rsa_key=get_rsa_key(),
            token_response_overrides={"refresh_token": "oidc-refresh-token"},
        )
        assert response.status_code == 302
        user = User.objects.get(email="oidc-user@hangar.test")
        account = Account.objects.get(user=user, provider="oidc")
        # The tokens are stored server side ...
        assert account.access_token and account.id_token and account.refresh_token

        # ... and none of them, nor the identity link, is returned.
        for data in _list_and_detail(django_client, account):
            assert data["id"] == str(account.pk)
            assert data["provider"] == "oidc"
            assert not FORBIDDEN_FIELDS & set(data)
            body = str(data)
            for secret in (account.access_token, account.refresh_token, account.id_token):
                assert secret not in body
