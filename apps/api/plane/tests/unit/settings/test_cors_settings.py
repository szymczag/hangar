# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Cross-origin access fails closed (FORK.md row 226).

The settings are read when the module is imported, so each case imports it in a
fresh interpreter with only the variables under test set.
"""

import json
import os
import re
import subprocess
import sys

import pytest

from plane.settings import common
from plane.settings.common import _canonical_origin

pytestmark = pytest.mark.unit

NAMES = [
    "CORS_ALLOWED_ORIGINS",
    "CORS_ALLOWED_ORIGIN_REGEXES",
    "CORS_ALLOW_ALL_ORIGINS",
    "CORS_ALLOW_CREDENTIALS",
    "CORS_EXPOSE_HEADERS",
    "CSRF_TRUSTED_ORIGINS",
]
URL_VARIABLES = ["WEB_URL", "APP_BASE_URL", "ADMIN_BASE_URL", "SPACE_BASE_URL", "LIVE_BASE_URL"]
LOCALHOST = common.LOCAL_DEVELOPMENT_CORS_ORIGIN_REGEXES


def _load(module="plane.settings.common", **environment):
    """Import ``module`` with the URL and CORS variables cleared, then ``environment`` applied."""
    cleared = {"CORS_ALLOWED_ORIGINS", "DEBUG", *URL_VARIABLES}
    env = {key: value for key, value in os.environ.items() if key not in cleared}
    env.update({key: value for key, value in environment.items() if value is not None})
    env["DJANGO_SETTINGS_MODULE"] = module
    script = f"import json, {module} as s; print(json.dumps({{n: getattr(s, n) for n in {NAMES!r}}}))"
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=os.path.dirname(common.BASE_DIR),
        env=env,
        capture_output=True,
        text=True,
    )


def _settings(module="plane.settings.common", **environment):
    completed = _load(module, **environment)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _refused(module="plane.settings.common", **environment):
    completed = _load(module, **environment)
    assert completed.returncode != 0
    assert "ImproperlyConfigured" in completed.stderr
    return completed.stderr


def _allows(loaded, origin):
    return origin in loaded["CORS_ALLOWED_ORIGINS"] or any(
        re.match(pattern, origin) for pattern in loaded["CORS_ALLOWED_ORIGIN_REGEXES"]
    )


class TestNeverEveryOrigin:
    @pytest.mark.parametrize("module", ["plane.settings.common", "plane.settings.production", "plane.settings.local"])
    @pytest.mark.parametrize("debug", [None, "0", "1"])
    @pytest.mark.parametrize("origins", [None, "", "https://hangar.example.com"])
    def test_credentials_are_never_combined_with_every_origin(self, module, debug, origins):
        loaded = _settings(module, DEBUG=debug, CORS_ALLOWED_ORIGINS=origins)
        assert loaded["CORS_ALLOW_CREDENTIALS"] is True
        assert loaded["CORS_ALLOW_ALL_ORIGINS"] is False
        assert "*" not in loaded["CORS_ALLOWED_ORIGINS"]
        assert not _allows(loaded, "https://attacker.example")
        assert not _allows(loaded, "null")

    def test_retry_after_stays_exposed(self):
        assert _settings(CORS_ALLOWED_ORIGINS=None)["CORS_EXPOSE_HEADERS"] == ["Retry-After"]


class TestEmptyInProduction:
    @pytest.mark.parametrize("origins", [None, "", " , ,"])
    @pytest.mark.parametrize("module", ["plane.settings.common", "plane.settings.production"])
    def test_without_origins_or_urls_nothing_is_allowed(self, module, origins):
        loaded = _settings(module, DEBUG="0", CORS_ALLOWED_ORIGINS=origins)
        assert loaded["CORS_ALLOWED_ORIGINS"] == []
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == []
        assert loaded["CSRF_TRUSTED_ORIGINS"] == []

    def test_the_instance_urls_are_allowed(self):
        loaded = _settings(
            "plane.settings.production",
            WEB_URL="https://hangar.example.com/",
            APP_BASE_URL="https://hangar.example.com",
            ADMIN_BASE_URL="https://admin.example.com:8443/god-mode/",
            SPACE_BASE_URL="https://boards.example.com",
            LIVE_BASE_URL="https://hangar.example.com:443",
        )
        assert loaded["CORS_ALLOWED_ORIGINS"] == [
            "https://hangar.example.com",
            "https://admin.example.com:8443",
            "https://boards.example.com",
        ]
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == []
        # CSRF trusts only what the operator listed.
        assert loaded["CSRF_TRUSTED_ORIGINS"] == []

    def test_localhost_is_not_allowed(self):
        loaded = _settings("plane.settings.production", DEBUG="0", WEB_URL="https://hangar.example.com")
        assert not _allows(loaded, "http://localhost:3000")

    def test_a_debug_value_production_does_not_treat_as_debug_leaves_no_localhost_rule(self):
        loaded = _settings("plane.settings.production", DEBUG="2")
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == []


class TestDebug:
    @pytest.mark.parametrize(
        "module, debug",
        [("plane.settings.common", "1"), ("plane.settings.production", "1"), ("plane.settings.local", None)],
    )
    def test_localhost_on_any_port_is_allowed_without_a_list(self, module, debug):
        loaded = _settings(module, DEBUG=debug)
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == LOCALHOST
        for origin in ("http://localhost:3000", "http://127.0.0.1:3001", "https://localhost", "http://[::1]:3002"):
            assert _allows(loaded, origin), origin
        for origin in ("http://localhost.example.com", "http://evil.localhost", "http://localhost:3000.example"):
            assert not _allows(loaded, origin), origin
        assert loaded["CSRF_TRUSTED_ORIGINS"] == []

    def test_an_explicit_list_replaces_the_localhost_rule(self):
        loaded = _settings("plane.settings.local", CORS_ALLOWED_ORIGINS="http://localhost:3000")
        assert loaded["CORS_ALLOWED_ORIGINS"] == ["http://localhost:3000"]
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == []
        assert not _allows(loaded, "http://localhost:4000")

    def test_local_settings_with_debug_off_allow_no_localhost(self):
        assert _settings("plane.settings.local", DEBUG="0")["CORS_ALLOWED_ORIGIN_REGEXES"] == []


class TestValidEntries:
    def test_the_list_is_canonical_and_also_trusted_for_csrf(self):
        loaded = _settings(
            "plane.settings.production",
            CORS_ALLOWED_ORIGINS=" HTTPS://Hangar.Example.com/ ,http://hangar.example.com:80,"
            "https://hangar.example.com,http://10.0.0.1:8080,http://[2001:DB8::1]:3000,",
            WEB_URL="https://other.example.com",
        )
        expected = [
            "https://hangar.example.com",
            "http://hangar.example.com",
            "http://10.0.0.1:8080",
            "http://[2001:db8::1]:3000",
        ]
        # The operator's list replaces the derived one.
        assert loaded["CORS_ALLOWED_ORIGINS"] == expected
        assert loaded["CSRF_TRUSTED_ORIGINS"] == expected

    @pytest.mark.parametrize(
        "value, expected",
        [
            ("https://hangar.example.com", "https://hangar.example.com"),
            ("https://hangar.example.com/", "https://hangar.example.com"),
            ("https://hangar.example.com:443", "https://hangar.example.com"),
            ("https://hangar.example.com:8443", "https://hangar.example.com:8443"),
            ("http://localhost:3000", "http://localhost:3000"),
            ("http://plane_api:8000", "http://plane_api:8000"),
            ("http://vr-edge", "http://vr-edge"),
            ("http://[::1]", "http://[::1]"),
        ],
    )
    def test_canonical_origin(self, value, expected):
        assert _canonical_origin(value) == expected


INVALID = [
    "*",
    "https://*.example.com",
    "null",
    "NULL",
    "hangar.example.com",
    "//hangar.example.com",
    "https://hangar.example.com/app",
    "https://hangar.example.com//",
    "https://hangar.example.com/?x=1",
    "https://hangar.example.com?x=1",
    "https://hangar.example.com#top",
    "https://user:secret@hangar.example.com",
    "ftp://hangar.example.com",
    "file:///etc/passwd",
    "chrome-extension://abcdef",
    "https://",
    "https://hangar.example.com:99999",
    "https://hangar.example.com:port",
    "http://${APP_DOMAIN}",
    "https://hangar example.com",
    "https://[not-ipv6]",
]


class TestInvalidEntries:
    @pytest.mark.parametrize("value", INVALID)
    def test_canonical_origin_refuses(self, value):
        assert _canonical_origin(value) is None

    @pytest.mark.parametrize("module", ["plane.settings.common", "plane.settings.production"])
    @pytest.mark.parametrize("value", ["*", "null", "https://hangar.example.com/app", "https://*.example.com"])
    def test_startup_stops_naming_the_variable_and_entry(self, module, value):
        stderr = _refused(module, CORS_ALLOWED_ORIGINS=f"https://hangar.example.com,{value}")
        assert "CORS_ALLOWED_ORIGINS entry 2" in stderr
        assert "no path, no '*' wildcard and not 'null'" in stderr

    def test_one_bad_entry_among_good_ones_stops_startup(self):
        _refused(CORS_ALLOWED_ORIGINS="https://a.example.com,https://b.example.com/path,https://c.example.com")

    def test_user_information_is_not_echoed(self):
        stderr = _refused(CORS_ALLOWED_ORIGINS="https://user:hunter2@hangar.example.com")
        assert "hunter2" not in stderr
        assert "CORS_ALLOWED_ORIGINS entry 1 is not an origin" in stderr

    @pytest.mark.parametrize("value", INVALID)
    def test_every_invalid_form_stops_startup(self, value):
        _refused(CORS_ALLOWED_ORIGINS=value)

    def test_an_invalid_instance_url_is_skipped_not_derived(self):
        loaded = _settings(WEB_URL="not a url", ADMIN_BASE_URL="ftp://files.example.com")
        assert loaded["CORS_ALLOWED_ORIGINS"] == []
