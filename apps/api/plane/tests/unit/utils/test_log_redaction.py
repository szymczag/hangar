# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Rules of the request-log and activity-log redaction (plane.utils.log_redaction)."""

import json
import random
import subprocess
import sys
import textwrap
import time
from urllib.parse import quote

import pytest

from plane.utils import log_redaction
from plane.utils.log_redaction import (
    MAX_DEPTH,
    MAX_NODES,
    MAX_PARSE_BYTES,
    MAX_PARSE_DEPTH,
    MAX_STORED_BODY_CHARS,
    MAX_URL_VALUE_CHARS,
    REDACTED,
    TRUNCATED,
    is_sensitive_header,
    is_sensitive_key,
    json_depth_exceeds,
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

    def test_url_inside_a_url_value_is_replaced_whole(self):
        query = "next=" + quote("/a?next=/b?token=inner&token=outer&tab=2", safe="")
        assert redact_query_string(query) == "next=" + quote(
            f"/a?next={REDACTED}&token={REDACTED}&tab=2", safe="/:[]@!$'()*+,;"
        )

    @pytest.mark.parametrize(
        "inner", ["https://y.test/q", "%2Fb%23frag", "u@h", "/b%3Ftoken%3Dx", "https%3A%2F%2Fy.test", "u%40h"]
    )
    def test_nested_values_that_look_like_urls(self, inner):
        assert redact_url(f"https://x.test/p?next={inner}&tab=2") == f"https://x.test/p?next={REDACTED}&tab=2"

    @pytest.mark.parametrize("inner", ["%2Fb%253Ftoken%253Dx", "%2Fb%25%33Ftoken", "x%25", "%2fb%253ftoken%253dx"])
    def test_nested_values_with_an_encoded_percent_sign(self, inner):
        assert redact_url(f"https://x.test/p?next={inner}&tab=2") == f"https://x.test/p?next={REDACTED}&tab=2"

    def test_encoded_next_with_a_double_encoded_inner_url(self):
        # Decoded once, the next value is /a?next=%2Fb%253Ftoken%253Dx: its inner
        # parameter still holds %25 and is replaced whole.
        query = "next=" + quote("/a?next=%2Fb%253Ftoken%253Dx&tab=2", safe="")
        assert redact_query_string(query) == f"next={REDACTED}"
        assert redact_headers({"Referer": "https://x.test/a?next=%2Fb%253Ftoken%253Dx&tab=2"}) == {
            "Referer": f"https://x.test/a?next={REDACTED}&tab=2"
        }

    def test_nested_values_without_an_encoded_percent_sign_are_kept(self):
        url = "https://x.test/p?next=%2Fb%2Fc&rate=100%&tab=2"
        assert redact_url(url) == url

    def test_scheme_relative_userinfo(self):
        assert redact_url("//ada:pw@host.test/p?x=1") == f"//{REDACTED}@host.test/p?x=1"
        assert redact_query_string("next=%2F%2Fada%3Apw%40host.test%2Fp") == f"next=//{REDACTED}@host.test/p"
        # "://" inside the path or query is not a scheme.
        assert redact_url("/p/a://b@c") == "/p/a://b@c"

    def test_url_userinfo(self):
        assert redact_url("https://ada:pw@host.test:8080/p?x=1") == f"https://{REDACTED}@host.test:8080/p?x=1"
        # An "@" in the query is not userinfo, but inside a URL value it is replaced whole.
        assert redact_url("https://host.test/p?u=a@b") == f"https://host.test/p?u={REDACTED}"
        assert redact_query_string("next=https%3A%2F%2Fada%3Apw%40host.test%2Fa") == (
            f"next=https://{REDACTED}@host.test/a"
        )

    @pytest.mark.parametrize(
        "value", ["%2Finv%253Ftoken%253Dabc", "%2Finv%3Fnext%3D%252Fx%253Ftoken%253Dabc", "%2Fa%2523b"]
    )
    def test_value_still_encoded_after_one_decode_is_redacted(self, value):
        assert redact_query_string(f"next={value}&search=a") == f"next={REDACTED}&search=a"

    def test_long_url_value_is_a_marker(self):
        value = "%2Fx%3Fnext%3D" * 200
        assert len(value) > MAX_URL_VALUE_CHARS
        assert redact_query_string(f"next={value}") == f"next=[URL, {len(value)} characters]"
        assert redact_url("https://x.test/?" + "a" * MAX_URL_VALUE_CHARS) == (
            f"[URL, {len('https://x.test/?') + MAX_URL_VALUE_CHARS} characters]"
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
            ("//auth/reset-password/MQ/abc-123/", f"/auth/reset-password/{REDACTED}"),
            ("/Auth/Reset-Password/MQ/abc-123/", f"/auth/reset-password/{REDACTED}"),
            ("/auth//spaces//reset-password//MQ/abc-123", f"/auth/spaces/reset-password/{REDACTED}"),
            ("/auth/reset-password;v=1/MQ/abc-123/", f"/auth/reset-password;v=1/{REDACTED}"),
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

    def test_url_values_with_an_inner_query(self):
        data = {
            "url": "https://x.test/p?next=https://y.test/q?token=abc&tab=2",
            "redirect_uri": "https://app.test/cb?return=/a?code=1",
            "callback": "//ada:pw@host.test/cb",
        }
        assert redact_data(data) == {
            "url": f"https://x.test/p?next={REDACTED}&tab=2",
            "redirect_uri": f"https://app.test/cb?return={REDACTED}",
            "callback": f"//{REDACTED}@host.test/cb",
        }

    def test_url_values_with_a_double_encoded_inner_url(self):
        data = {
            "url": "https://h/cb?next=%2Fb%253Ftoken%253Dx",
            "next": "/a?next=%2Fb%253FTOKEN%253Dx&tab=2",
            "callback": "https://h/cb?next=%2Fb%2Fc&tab=2",
        }
        assert redact_data(data) == {
            "url": f"https://h/cb?next={REDACTED}",
            "next": f"/a?next={REDACTED}&tab=2",
            "callback": "https://h/cb?next=%2Fb%2Fc&tab=2",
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

    @pytest.mark.parametrize(
        "body",
        [
            (b"[" * 100_000) + (b"]" * 100_000),
            b"[" * 100_000,
            b'{"a":' * 50_000 + b"1" + b"}" * 50_000,
            b'[{"token":"deep-secret","next":' * (MAX_PARSE_DEPTH // 2) + b"[]" + b"}]" * (MAX_PARSE_DEPTH // 2),
        ],
        ids=["closed", "unclosed", "objects", "just-over-the-limit"],
    )
    def test_deeply_nested_json_is_not_parsed(self, monkeypatch, body):
        def fail(*args, **kwargs):
            raise AssertionError("an over-deep body must not be parsed")

        monkeypatch.setattr(log_redaction.json, "loads", fail)
        assert redact_body(body) == f"[Non-JSON body, {len(body)} bytes]"

    def test_nesting_up_to_the_parse_limit_is_parsed_and_cut(self):
        body = b'[{"token":"deep-secret","n":' * (MAX_PARSE_DEPTH // 2) + b"1" + b"}]" * (MAX_PARSE_DEPTH // 2)
        assert not json_depth_exceeds(body)
        stored = redact_body(body)
        assert "deep-secret" not in stored
        assert stored.startswith(f'[{{"token":"{REDACTED}","n":[{{"token":"{REDACTED}"')
        assert _depth(json.loads(stored)) == MAX_DEPTH
        assert f'"{TRUNCATED}"' in stored

    def test_deeply_nested_json_does_not_crash_a_small_thread_stack(self):
        # The C JSON decoder recurses on the C stack. A thread's stack (an
        # asgiref worker thread, a pytest-xdist worker) overflows long before
        # Python's recursion limit, which kills the process with SIGSEGV
        # instead of raising RecursionError. Run in a child process with a
        # small thread stack so the outcome does not depend on the runner.
        script = textwrap.dedent(
            """
            import importlib.util, sys, threading

            # Loaded by path: the module has no Django imports, the package does.
            spec = importlib.util.spec_from_file_location("log_redaction", sys.argv[1])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            results = []
            threading.stack_size(256 * 1024)
            for body in (b"[" * 100_000 + b"]" * 100_000, b"[" * 100_000):
                thread = threading.Thread(target=lambda: results.append(module.redact_body(body)))
                thread.start()
                thread.join()
            print("|".join(results))
            """
        )
        completed = subprocess.run(
            [sys.executable, "-c", script, log_redaction.__file__], capture_output=True, text=True, timeout=60
        )
        assert completed.returncode == 0, (completed.returncode, completed.stderr[-2000:])
        assert completed.stdout.strip() == "[Non-JSON body, 200000 bytes]|[Non-JSON body, 100000 bytes]"

    def test_huge_array_is_bounded_and_fast(self):
        body = json.dumps([{"token": "s", "n": i} for i in range(30_000)]).encode()
        assert MAX_STORED_BODY_CHARS < len(body) < MAX_PARSE_BYTES
        started = time.monotonic()
        stored = redact_body(body)
        assert time.monotonic() - started < 2
        assert '"s"' not in stored
        assert stored.startswith(f'[{{"token":"{REDACTED}","n":0}}')
        assert len(stored) < MAX_STORED_BODY_CHARS + 100

    def test_deeply_nested_url_values_at_the_parse_limit_are_fast(self):
        nested = "https://x.test/?token=deep-secret&next=" + "https://x.test/?next=" * 95
        assert len(nested) < MAX_URL_VALUE_CHARS
        items = []
        while len(json.dumps(items)) < MAX_PARSE_BYTES - 2 * len(nested) - 100:
            items.append({"url": nested, "next": "https://x.test/?next=" * 200})
        body = json.dumps(items).encode()
        assert len(body) < MAX_PARSE_BYTES

        started = time.monotonic()
        stored = redact_body(body)
        elapsed = time.monotonic() - started

        assert elapsed < 0.5, elapsed
        assert "deep-secret" not in stored


@pytest.mark.unit
class TestBoundedURLWork:
    def test_deeply_nested_query_is_fast_and_bounded(self):
        query = "&".join(["next=" + "%2Fx%3Fnext%3D" * 140 + "%2Fx%3Ftoken%3Dq"] * 500)
        assert len(query) > 512 * 1024
        started = time.monotonic()
        result = redact_query_string(query)
        elapsed = time.monotonic() - started
        assert elapsed < 0.5, elapsed
        # One level is parsed; the URL nested in it is replaced whole.
        assert result == "&".join([f"next=/x%3Fnext%3D{REDACTED}"] * 500)

    def test_one_mebibyte_nested_query_value(self):
        query = "next=" + "%2Fx%3Fnext%3D" * 75_000
        assert len(query) > MAX_PARSE_BYTES
        started = time.monotonic()
        assert redact_query_string(query) == f"next=[URL, {len(query) - 5} characters]"
        assert time.monotonic() - started < 0.5

    def test_deeply_nested_referer(self):
        referer = "https://app.test/login?" + "next=/x?" * 300 + "token=r"
        started = time.monotonic()
        redacted = redact_headers({"Referer": referer[:MAX_URL_VALUE_CHARS]})
        long = redact_headers({"Referer": referer * 50})
        assert time.monotonic() - started < 0.5
        assert redacted["Referer"] == f"https://app.test/login?next={REDACTED}"
        assert long["Referer"] == f"[URL, {len(referer) * 50} characters]"


def _depth(value):
    if isinstance(value, dict):
        return 1 + max((_depth(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(item) for item in value), default=0)
    return 0


_TRICKY_TEXT = ["[", "]", "{", "}", '"', "\\", '\\"', '\\\\"', "a", "\\u005b", "\\n"]


def _random_value(rng, depth):
    choice = rng.random()
    if depth <= 0 or choice < 0.3:
        return "".join(rng.choice(_TRICKY_TEXT) for _ in range(rng.randint(0, 6)))
    if choice < 0.65:
        return [_random_value(rng, depth - 1) for _ in range(rng.randint(0, 3))]
    return {
        "".join(rng.choice(_TRICKY_TEXT) for _ in range(rng.randint(0, 4))): _random_value(rng, depth - 1)
        for _ in range(rng.randint(0, 3))
    }


@pytest.mark.unit
class TestJsonDepthScan:
    @pytest.mark.parametrize(
        "text, depth",
        [
            ("", 0),
            ("1", 0),
            ("[]", 1),
            ('{"a":[{"b":[]}]}', 4),
            ('["[[[[", "{{{{"]', 1),
            ('["\\"[[[["]', 1),
            ('["\\\\", [[]]]', 3),
            ('["\\\\\\"[[", [1]]', 2),
            ('{"k\\"[": {"v": "]]]]\\\\"}}', 2),
        ],
    )
    def test_counts_only_brackets_outside_strings(self, text, depth):
        if text:
            json.loads(text)
        assert json_depth_exceeds(text, depth - 1) is (depth > 0)
        assert json_depth_exceeds(text, depth) is False

    def test_matches_the_parsed_depth_of_random_documents(self):
        rng = random.Random(248)
        for _ in range(3000):
            value = _random_value(rng, rng.randint(0, 8))
            for ensure_ascii in (True, False):
                text = json.dumps(value, ensure_ascii=ensure_ascii)
                depth = _depth(json.loads(text))
                for limit in (depth - 1, depth) if depth else (0,):
                    assert json_depth_exceeds(text, limit) is (depth > limit), (text, limit)
                assert json_depth_exceeds(text.encode(), depth) is False

    @pytest.mark.parametrize(
        "text",
        [
            "[" * (MAX_PARSE_DEPTH + 1),
            "[" * (MAX_PARSE_DEPTH + 1) + "x",
            '"' + "]" * 5 + '"' + "[" * (MAX_PARSE_DEPTH + 1),
            "]" * 5 + "[" * (MAX_PARSE_DEPTH + 6),
            '\\"' + "[" * (MAX_PARSE_DEPTH + 1),
        ],
    )
    def test_malformed_text_is_never_undercounted(self, text):
        # The decoder stops at the first error; the scan must report at least
        # the nesting it would reach before that point.
        assert json_depth_exceeds(text)

    def test_is_linear_on_large_inputs(self):
        wide = json.dumps([{"name": "[{" * 10, "items": list(range(10))} for _ in range(20_000)]).encode()
        deep = b"[" * MAX_PARSE_BYTES
        started = time.monotonic()
        assert not json_depth_exceeds(wide)
        assert json_depth_exceeds(deep)
        assert time.monotonic() - started < 0.5
