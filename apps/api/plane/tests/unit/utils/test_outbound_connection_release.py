# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A request holds no database connection while another service answers."""

from types import SimpleNamespace

import pytest
from django.db import connection

from plane.app.views.external import base as external
from plane.authentication.adapter import base as adapter_module
from plane.authentication.adapter import oauth as oauth_module


@pytest.fixture
def held(transactional_db):
    """Open a connection as earlier queries of the request do, and record it."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    assert connection.connection is not None
    return []


@pytest.mark.unit
def test_an_assistant_call_holds_no_connection_and_ends(held, monkeypatch):
    options = {}

    def create(**kwargs):
        held.append(connection.connection is not None)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="text"))])

    def client(**kwargs):
        options.update(kwargs)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    monkeypatch.setattr(external, "OpenAI", client)

    assert external.get_llm_response("task", "prompt", "key", "gpt-4o", "openai") == ("text", None)
    assert held == [False]
    assert options["timeout"] == 120
    assert options["max_retries"] == 1


@pytest.mark.unit
def test_a_sign_in_provider_call_holds_no_connection(held, monkeypatch):
    monkeypatch.setattr(
        oauth_module, "fetch_validated", lambda *args, **kwargs: held.append(connection.connection is not None)
    )
    adapter = oauth_module.OauthAdapter.__new__(oauth_module.OauthAdapter)
    monkeypatch.setattr(adapter, "outbound_allowlist", lambda: (None, None), raising=False)
    monkeypatch.setattr(adapter, "outbound_required_origin", lambda: None, raising=False)

    adapter.fetch("GET", "https://provider.example.com/user")

    assert held == [False]


@pytest.mark.unit
def test_an_avatar_download_holds_no_connection(held, monkeypatch):
    def download(*args, **kwargs):
        held.append(connection.connection is not None)
        raise OSError("unreachable")

    monkeypatch.setattr(adapter_module, "pinned_fetch_following_redirects", download)
    adapter = adapter_module.Adapter.__new__(adapter_module.Adapter)
    monkeypatch.setattr(adapter, "get_avatar_download_headers", lambda: {}, raising=False)

    assert adapter.download_and_upload_avatar("https://provider.example.com/a.png", None) is None
    assert held == [False]
