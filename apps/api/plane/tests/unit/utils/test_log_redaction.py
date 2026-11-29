# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Rules of the request-log and activity-log redaction (plane.utils.log_redaction)."""

import json
import time

import pytest

from plane.utils import log_redaction
from plane.utils.log_redaction import (
    MAX_DEPTH,
    MAX_NODES,
    MAX_PARSE_BYTES,
    MAX_STORED_BODY_CHARS,
    REDACTED,
    TRUNCATED,
    is_sensitive_header,
    is_sensitive_key,
    redact_body,
    redact_data,
    redact_headers,
    redact_path,
    redact_query_string,
    redact_url,
)


@pytest.mark.unit
class TestHeaderRules:
    @pytest.mark.parametrize(
        "name",
        [
            "Cookie",
            "Set-Cookie",
            "Authorization",
            "Proxy-Authorization",
            "X-Api-Key",
            "X-CSRFToken",
            "X-XSRF-TOKEN",
            "X-Session-Id",
            "X-Auth-Token",
            "X-Upstream-Secret",
            "X-Admin-Secret-Key",
            "Live-Server-Secret-Key",
            "X-Amz-Signature",
            "X-Client-Credential",
            "X-Password",
        ],
    )
    def test_credential_headers(self, name):
        assert is_sensitive_header(name)

    @pytest.mark.parametrize(
        "name", ["Content-Type", "Content-Length", "User-Agent", "Accept", "X-Request-Id", "Host", "Referer"]
    )
    def test_ordinary_headers(self, name):
        assert not is_sensitive_header(name)

    def test_redact_headers_keeps_ordinary_values(self):
        headers = {
            "Cookie": "session-id=abc",
            "X-Csrftoken": "csrf",
            "Proxy-Authorization": "Basic xyz",
            "Content-Type": "application/json",
            "Referer": "https://app.example/invite?token=abc&tab=2#frag",
        }
        assert redact_headers(headers) == {
            "Cookie": REDACTED,
            "X-Csrftoken": REDACTED,
            "Proxy-Authorization": REDACTED,
            "Content-Type": "application/json",
            "Referer": f"https://app.example/invite?token={REDACTED}&tab=2",
        }


@pytest.mark.unit
class TestKeyRules:
    @pytest.mark.parametrize(
        "name",
        [
            "token",
            "access_token",
            "refreshToken",
            "client_secret",
            "password",
            "new_password",
            "old_passwd",
            "api_key",
            "apiKey",
            "csrfmiddlewaretoken",
            "session_id",
            "sessionid",
            "X-Amz-Credential",
            "X-Amz-Signature",
            "private_key",
            "code",
            "otp",
            "cookie",
            "password1",
            "password_confirm",
            "secret_value",
            "access_key",
            "AWS_ACCESS_KEY",
            "magic_code",
            "invite_code",
            "totp",
            "mfa_otp",
            "jwt",
            "id_jwt_payload",
            "pwd",
            "user_pwd",
            "passphrase",
            "key_passphrase",
        ],
    )
    def test_credential_keys(self, name):
        assert is_sensitive_key(name)

    @pytest.mark.parametrize(
        "name",
        [
            "search",
            "name",
            "description",
            "per_page",
            "cursor",
            "token_count",
            "keys",
            # Fields of the public API that are plain identifiers.
            "key",
            "external_id",
            "external_source",
            "reaction_code",
            "country_code",
            "error_code",
            "status_code",
            "unicode",
            "logo_props",
        ],
    )
    def test_ordinary_keys(self, name):
        assert not is_sensitive_key(name)


@pytest.mark.unit
class TestQueryString:
    def test_redacts_credential_values_only(self):
        assert redact_query_string("token=abc&search=hello&per_page=20") == f"token={REDACTED}&search=hello&per_page=20"

    def test_matches_encoded_names(self):
        assert redact_query_string("%74oken=abc&access%5Ftoken=x&a+b=c") == (
            f"%74oken={REDACTED}&access%5Ftoken={REDACTED}&a+b=c"
        )

    def test_url_parameters_keep_their_url(self):
        query = "next_path=%2Finvitations%3Ftoken%3Dabc%26tab%3D2&redirect=https%3A%2F%2Fx.test%2Fok&search=a"
        assert redact_query_string(query) == (
            "next_path=/invitations%3Ftoken%3D[REDACTED]%26tab%3D2&redirect=https%3A%2F%2Fx.test%2Fok&search=a"
        )

    def test_empty_and_bare_parameters(self):
        assert redact_query_string("") == ""
        assert redact_query_string(None) == ""
        assert redact_query_string("token&flag=&search=x") == "token&flag=&search=x"

    def test_parameter_budget(self):
        query = "&".join(["a=1"] * (MAX_NODES + 10))
        parts = redact_query_string(query).split("&")
        assert len(parts) == MAX_NODES + 1
        assert parts[-1] == TRUNCATED

    def test_redact_url_drops_fragment(self):
        assert redact_url("https://x.test/p?code=1#k") == f"https://x.test/p?code={REDACTED}"
        assert redact_url("https://x.test/p#token=1") == "https://x.test/p"


@pytest.mark.unit
class TestPath:
    def test_replaces_credential_url_arguments(self):
        assert (
            redact_path("/auth/reset-password/MQ/abc-123/", {"uidb64": "MQ", "token": "abc-123"})
            == f"/auth/reset-password/MQ/{REDACTED}/"
        )

    @pytest.mark.parametrize(
        "path, expected",
        [
            ("/auth/reset-password/MQ/abc-123", f"/auth/reset-password/{REDACTED}"),
            ("/auth/reset-password/MQ/abc-123/extra/", f"/auth/reset-password/{REDACTED}"),
            ("/auth/spaces/reset-password/MQ/abc-123/", f"/auth/spaces/reset-password/{REDACTED}"),
            ("/auth/reset-password/", "/auth/reset-password/"),
            ("/auth/forgot-password/", "/auth/forgot-password/"),
        ],
    )
    def test_unresolved_reset_paths_fall_back_to_the_prefix(self, path, expected):
        assert redact_path(path, None) == expected

    def test_keeps_paths_without_credential_arguments(self):
        path = "/api/v1/workspaces/acme/projects/5/"
        assert redact_path(path, {"slug": "acme", "project_id": "5"}) == path
        assert redact_path(path, None) == path


@pytest.mark.unit
class TestRedactData:
    def test_redacts_at_any_depth(self):
        data = {
            "name": "Ada",
            "password": "p",
            "nested": [{"profile": {"refresh_token": "t", "theme": "dark"}}],
            "settings": {"token": {"value": "whole-object-goes"}},
        }
        assert redact_data(data) == {
            "name": "Ada",
            "password": REDACTED,
            "nested": [{"profile": {"refresh_token": REDACTED, "theme": "dark"}}],
            "settings": {"token": REDACTED},
        }

    def test_url_values_keep_their_url(self):
        data = {"url": "https://x.test/doc?sig=1&X-Amz-Signature=abc#frag", "next": 5, "title": "a?token=b"}
        assert redact_data(data) == {
            "url": f"https://x.test/doc?sig=1&X-Amz-Signature={REDACTED}",
            "next": 5,
            "title": "a?token=b",
        }

    def test_depth_limit(self):
        data = current = {}
        for _ in range(MAX_DEPTH + 5):
            current["child"] = {}
            current = current["child"]
        expected = TRUNCATED
        for _ in range(MAX_DEPTH):
            expected = {"child": expected}
        assert redact_data(data) == expected

    def test_cycle_ends_at_depth_limit(self):
        data = {"name": "loop"}
        data["self"] = data
        result = redact_data(data)
        for _ in range(MAX_DEPTH - 1):
            result = result["self"]
        assert result["self"] == TRUNCATED

    def test_node_budget(self):
        data = list(range(MAX_NODES * 4))
        result = redact_data(data)
        assert len(result) < MAX_NODES + 1
        assert result[-1] == TRUNCATED

    def test_node_budget_spans_branches(self):
        data = {f"k{i}": list(range(100)) for i in range(MAX_NODES)}
        result = redact_data(data)
        assert result[TRUNCATED] == TRUNCATED
        assert len(result) < MAX_NODES // 50


@pytest.mark.unit
class TestRedactBody:
    def test_json_body_is_redacted_compact_json(self):
        body = json.dumps({"name": "Ada", "credentials": {"user": "a"}, "items": [{"api_key": "k"}]}).encode()
        assert json.loads(redact_body(body)) == {
            "name": "Ada",
            "credentials": REDACTED,
            "items": [{"api_key": REDACTED}],
        }

    def test_empty_body(self):
        assert redact_body(b"") is None
        assert redact_body(None) is None

    @pytest.mark.parametrize(
        "body",
        [
            b"password=secret&name=x",
            b"--boundary\r\nContent-Disposition: form-data; name=file\r\n\r\nsecret\r\n--boundary--",
            b"\x89PNG\r\n\x1a\n\x00\x01secret",
            b"\xff\xfe\xfdsecret",
            b'{"password": "secret"',
        ],
    )
    def test_non_json_body_is_size_only(self, body):
        stored = redact_body(body)
        assert stored == f"[Non-JSON body, {len(body)} bytes]"
        assert "secret" not in stored

    def test_size_cap(self):
        # The credential comes first, so it is inside the stored part.
        description = "x" * (MAX_STORED_BODY_CHARS * 2)
        body = json.dumps({"token": "size-cap-secret", "description": description}).encode()
        redacted = json.dumps({"token": REDACTED, "description": description}, separators=(",", ":"))

        stored = redact_body(body)

        assert stored == f"{redacted[:MAX_STORED_BODY_CHARS]}...[Truncated, {len(redacted)} characters]"
        assert stored.startswith(f'{{"token":"{REDACTED}","description":"xxx')
        assert "size-cap-secret" not in stored

    def test_over_large_body_is_not_parsed(self, monkeypatch):
        def fail(*args, **kwargs):
            raise AssertionError("an over-large body must not be parsed")

        monkeypatch.setattr(log_redaction.json, "loads", fail)
        body = b"{" + b" " * MAX_PARSE_BYTES + b"}"
        assert redact_body(body) == f"[Non-JSON body, {len(body)} bytes]"

    def test_deeply_nested_json_is_bounded(self):
        body = (b"[" * 100_000) + (b"]" * 100_000)
        stored = redact_body(body)
        # Either the parser refuses the nesting or the walk cuts it at MAX_DEPTH.
        assert stored == f"[Non-JSON body, {len(body)} bytes]" or stored.count("[") <= MAX_DEPTH

    def test_huge_array_is_bounded_and_fast(self):
        body = json.dumps([{"token": "s", "n": i} for i in range(30_000)]).encode()
        assert MAX_STORED_BODY_CHARS < len(body) < MAX_PARSE_BYTES
        started = time.monotonic()
        stored = redact_body(body)
        assert time.monotonic() - started < 2
        assert '"s"' not in stored
        assert stored.startswith(f'[{{"token":"{REDACTED}","n":0}}')
        assert len(stored) < MAX_STORED_BODY_CHARS + 100
