# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""An OAuth provider signs users in only while God Mode has it switched on.

Client credentials alone do not make a provider usable: GitHub, GitLab and
Gitea also require their ``IS_<PROVIDER>_ENABLED`` instance setting to be
``"1"``, on initiation and on the callback, for the app and for spaces.
Google, OIDC and SAML enforce the same rule and have their own contract tests.
"""

import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES
from plane.authentication.provider.oauth.gitea import GiteaOAuthProvider
from plane.authentication.provider.oauth.github import GitHubOAuthProvider
from plane.authentication.provider.oauth.gitlab import GitLabOAuthProvider
from plane.authentication.views.app.gitea import GITEA_TRANSACTION_APP
from plane.authentication.views.app.github import GITHUB_TRANSACTION_APP
from plane.authentication.views.app.gitlab import GITLAB_TRANSACTION_APP
from plane.authentication.views.space.gitea import GITEA_TRANSACTION_SPACE
from plane.authentication.views.space.github import GITHUB_TRANSACTION_SPACE
from plane.authentication.views.space.gitlab import GITLAB_TRANSACTION_SPACE
from plane.license.models import Instance, InstanceConfiguration

PROVIDERS = {
    "GITHUB": {
        "class": GitHubOAuthProvider,
        "host": None,
        "auth_origin": "https://github.com",
        "app": ("github-initiate", "github-callback", GITHUB_TRANSACTION_APP),
        "space": ("space-github-initiate", "space-github-callback", GITHUB_TRANSACTION_SPACE),
    },
    "GITLAB": {
        "class": GitLabOAuthProvider,
        "host": "https://gitlab.example.com",
        "auth_origin": "https://gitlab.example.com",
        "app": ("gitlab-initiate", "gitlab-callback", GITLAB_TRANSACTION_APP),
        "space": ("space-gitlab-initiate", "space-gitlab-callback", GITLAB_TRANSACTION_SPACE),
    },
    "GITEA": {
        "class": GiteaOAuthProvider,
        "host": "https://gitea.example.com",
        "auth_origin": "https://gitea.example.com",
        "app": ("gitea-initiate", "gitea-callback", GITEA_TRANSACTION_APP),
        "space": ("space-gitea-initiate", "space-gitea-callback", GITEA_TRANSACTION_SPACE),
    },
}

CASES = [(name, surface) for name in PROVIDERS for surface in ("app", "space")]


@pytest.fixture
def setup_instance(db):
    instance_id = uuid.uuid4() if not Instance.objects.exists() else Instance.objects.first().id
    return Instance.objects.update_or_create(
        id=instance_id,
        defaults={
            "instance_name": "Test Instance",
            "instance_id": str(uuid.uuid4()),
            "current_version": "1.0.0",
            "domain": "http://localhost:8000",
            "last_checked_at": timezone.now(),
            "is_setup_done": True,
        },
    )[0]


def set_config(key, value, category):
    InstanceConfiguration.objects.update_or_create(
        key=key,
        defaults={"value": value, "category": category, "is_encrypted": False},
    )


def configure(name, *, enabled):
    """Store credentials for the provider, with its God Mode switch on or off."""
    set_config(f"{name}_CLIENT_ID", f"{name.lower()}-client", name)
    set_config(f"{name}_CLIENT_SECRET", f"{name.lower()}-secret", name)
    if PROVIDERS[name]["host"]:
        set_config(f"{name}_HOST", PROVIDERS[name]["host"], name)
    set_config(f"IS_{name}_ENABLED", "1" if enabled else "0", name)


def error_code_of(response):
    query = parse_qs(urlparse(response["Location"]).query)
    return int(query["error_code"][0]) if "error_code" in query else None


@pytest.mark.contract
@pytest.mark.django_db
@pytest.mark.parametrize("name,surface", CASES, ids=[f"{n.lower()}-{s}" for n, s in CASES])
class TestOAuthProviderEnabledSwitch:
    def test_switched_off_provider_refuses_initiation(self, name, surface, setup_instance):
        configure(name, enabled=False)
        initiate_url, _, transaction_key = PROVIDERS[name][surface]
        client = Client()

        response = client.get(reverse(initiate_url))

        assert response.status_code == 302
        assert error_code_of(response) == AUTHENTICATION_ERROR_CODES[f"{name}_NOT_CONFIGURED"]
        assert not response["Location"].startswith(PROVIDERS[name]["auth_origin"])

    def test_switched_off_provider_refuses_in_flight_callback(self, name, surface, setup_instance, create_user):
        configure(name, enabled=True)
        initiate_url, callback_url, transaction_key = PROVIDERS[name][surface]
        client = Client()
        client.get(reverse(initiate_url))
        state = client.session[transaction_key]["state"]

        InstanceConfiguration.objects.filter(key=f"IS_{name}_ENABLED").update(value="0")
        with patch.object(PROVIDERS[name]["class"], "authenticate", return_value=create_user) as authenticate:
            response = client.get(reverse(callback_url), {"code": "oauth-code", "state": state})

        assert response.status_code == 302
        assert error_code_of(response) == AUTHENTICATION_ERROR_CODES[f"{name}_NOT_CONFIGURED"]
        authenticate.assert_not_called()
        assert "_auth_user_id" not in client.session

    def test_switched_on_provider_signs_in(self, name, surface, setup_instance, create_user):
        configure(name, enabled=True)
        initiate_url, callback_url, transaction_key = PROVIDERS[name][surface]
        client = Client()

        initiate_response = client.get(reverse(initiate_url))
        assert initiate_response.status_code == 302
        assert initiate_response["Location"].startswith(PROVIDERS[name]["auth_origin"])
        state = client.session[transaction_key]["state"]

        with patch.object(PROVIDERS[name]["class"], "authenticate", return_value=create_user) as authenticate:
            response = client.get(reverse(callback_url), {"code": "oauth-code", "state": state})

        assert response.status_code == 302
        assert error_code_of(response) is None
        authenticate.assert_called_once()
        assert client.session["_auth_user_id"] == str(create_user.id)
