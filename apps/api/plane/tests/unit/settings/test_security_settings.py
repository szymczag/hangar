# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Security settings the fork depends on (FORK.md, "Security invariants", S13).

The module-level defaults are read in a fresh interpreter, because the settings
under test are evaluated once at import and the test settings override some of
them.
"""

import json
import os
import re
import subprocess
import sys

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from plane.settings import common

pytestmark = pytest.mark.unit


def _fresh_settings(names, **environment):
    """Import plane.settings.common in a new interpreter and return some values."""
    env = {key: value for key, value in os.environ.items() if key not in environment}
    env.update({key: value for key, value in environment.items() if value is not None})
    script = (
        f"import json, plane.settings.common as c; print(json.dumps({{n: getattr(c, n) for n in {list(names)!r}}}))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=os.path.dirname(common.BASE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


class TestObjectStorage:
    def test_stored_objects_get_no_acl(self):
        """Objects are private: nothing is written public-read through the default storage."""
        assert common.AWS_DEFAULT_ACL is None
        assert _fresh_settings(["AWS_DEFAULT_ACL"], USE_MINIO="1")["AWS_DEFAULT_ACL"] is None


class TestMiddleware:
    def test_content_security_policy_middleware_is_installed(self):
        assert "plane.middleware.content_security_policy.ContentSecurityPolicyMiddleware" in common.MIDDLEWARE
        assert "plane.middleware.content_security_policy.ContentSecurityPolicyMiddleware" in settings.MIDDLEWARE


class TestCorsExposeHeaders:
    def test_retry_after_is_readable_cross_origin(self):
        """The web app reads Retry-After on a 429 from the upload budget."""
        assert "Retry-After" in common.CORS_EXPOSE_HEADERS
        assert "Retry-After" in settings.CORS_EXPOSE_HEADERS


class TestSecretKey:
    def test_published_values_are_flagged(self):
        assert {
            "60gp0byfz2dvffa45cxl20p1scy9xbpf6d8c5y0geejgkyp1b5",
            "change-this-key-on-deployment",
        } <= common._INSECURE_SECRET_KEYS

    def test_an_empty_key_falls_back_to_a_random_one(self):
        first = _fresh_settings(["SECRET_KEY"], SECRET_KEY="")["SECRET_KEY"]
        second = _fresh_settings(["SECRET_KEY"], SECRET_KEY="")["SECRET_KEY"]
        assert first and second and first != second
        assert first not in common._INSECURE_SECRET_KEYS


class TestAdminWebAuthnDefault:
    def test_second_factor_is_required_unless_the_operator_turns_it_off(self):
        assert _fresh_settings(["ADMIN_WEBAUTHN_REQUIRED"], ADMIN_WEBAUTHN_REQUIRED=None) == {
            "ADMIN_WEBAUTHN_REQUIRED": True
        }
        assert _fresh_settings(["ADMIN_WEBAUTHN_REQUIRED"], ADMIN_WEBAUTHN_REQUIRED="0") == {
            "ADMIN_WEBAUTHN_REQUIRED": False
        }


class TestValidators:
    @pytest.mark.parametrize(
        "value",
        [
            "10/minute",
            "1/second",
            "300/hour",
            "5/day",
            "60/min",
            "60/m",
            "60/minutes",
            "60/s",
            "2/days",
            "010/hour",
            # The bounds: six significant digits, three leading zeros, 16 letters.
            "999999/minute",
            "000999999/minute",
            "100000/minute",
            "1/mmmmmmmmmmmmmmmm",
        ],
    )
    def test_rate_accepts_drf_syntax(self, monkeypatch, value):
        monkeypatch.setenv("HANGAR_TEST_RATE", value)
        assert common._rate_setting("HANGAR_TEST_RATE", "10/minute") == value

    @pytest.mark.parametrize("value", [" 60/minute", "60/minute ", "\t60/min\n"])
    def test_rate_accepts_surrounding_whitespace(self, monkeypatch, value):
        monkeypatch.setenv("HANGAR_TEST_RATE", value)
        assert common._rate_setting("HANGAR_TEST_RATE", "10/minute") == value.strip()

    @pytest.mark.parametrize("value", ["60/minute", "60/min", "60/m", " 60/minutes "])
    def test_every_accepted_rate_parses_in_drf(self, monkeypatch, value):
        from rest_framework.throttling import SimpleRateThrottle

        monkeypatch.setenv("HANGAR_TEST_RATE", value)
        assert SimpleRateThrottle.parse_rate(None, common._rate_setting("HANGAR_TEST_RATE", "10/minute")) == (60, 60)

    @pytest.mark.parametrize(
        "value",
        [
            "0/minute",
            "00/minute",
            "-1/minute",
            "10/fortnight",
            "10/Minute",
            "10/",
            "/minute",
            "",
            "   ",
            "10",
            "10/minute;",
            "10 / minute",
            "1.5/minute",
            "unlimited",
            "1000000/minute",
            "9999999/minute",
            "0000999999/minute",
            "1/mmmmmmmmmmmmmmmmm",
        ],
    )
    def test_rate_refuses_anything_else(self, monkeypatch, value):
        monkeypatch.setenv("HANGAR_TEST_RATE", value)
        with pytest.raises(ImproperlyConfigured):
            common._rate_setting("HANGAR_TEST_RATE", "10/minute")

    def test_a_count_past_the_integer_string_limit_is_refused_as_configuration(self, monkeypatch):
        """Python's int() refuses more than 4300 digits with a bare ValueError."""
        monkeypatch.setenv("HANGAR_TEST_RATE", "9" * 5000 + "/minute")
        with pytest.raises(ImproperlyConfigured, match="count from 1 to 999999"):
            common._rate_setting("HANGAR_TEST_RATE", "10/minute")

    def test_the_largest_count_parses_in_drf(self, monkeypatch):
        from rest_framework.throttling import SimpleRateThrottle

        monkeypatch.setenv("HANGAR_TEST_RATE", "999999/hour")
        rate = common._rate_setting("HANGAR_TEST_RATE", "10/minute")
        assert SimpleRateThrottle.parse_rate(None, rate) == (999999, 3600)

    def test_bounded_integer_accepts_the_range(self, monkeypatch):
        monkeypatch.setenv("HANGAR_TEST_INT", "5")
        assert common._bounded_integer_setting("HANGAR_TEST_INT", 1, 1, 10) == 5
        monkeypatch.delenv("HANGAR_TEST_INT")
        assert common._bounded_integer_setting("HANGAR_TEST_INT", 3, 1, 10) == 3

    @pytest.mark.parametrize("value", ["0", "11", "five", "", "1e3"])
    def test_bounded_integer_refuses_out_of_range_or_non_integer(self, monkeypatch, value):
        monkeypatch.setenv("HANGAR_TEST_INT", value)
        with pytest.raises(ImproperlyConfigured):
            common._bounded_integer_setting("HANGAR_TEST_INT", 1, 1, 10)

    @pytest.mark.parametrize(
        "name,value",
        [
            ("CALENDAR_CAPACITY_USER_RATE", "unlimited"),
            ("CAPACITY_MAX_ACTIVE_HOLDS_PER_USER", "100000"),
            ("ASSET_UPLOAD_RATE_LIMIT", "unlimited"),
            ("ASSET_UPLOAD_RATE_LIMIT", "0/minute"),
            ("ASSET_UPLOAD_RATE_LIMIT", "-5/minute"),
            ("PAGE_DUPLICATE_RATE_LIMIT", "fast"),
            ("ISSUE_EXPORT_RATE_LIMIT", "0/hour"),
            ("ISSUE_COPY_RATE_LIMIT", "0/hour"),
            ("ISSUE_EXPORT_RATE_LIMIT", "1000000/hour"),
            ("ISSUE_EXPORT_RATE_LIMIT", "9" * 5000 + "/hour"),
            ("API_KEY_RATE_LIMIT", "1000000/minute"),
            ("API_KEY_RATE_LIMIT", "9" * 5000 + "/minute"),
        ],
    )
    def test_a_malformed_value_stops_the_settings_from_loading(self, name, value):
        with pytest.raises(subprocess.CalledProcessError) as raised:
            _fresh_settings([name], **{name: value})
        assert "ImproperlyConfigured" in raised.value.stderr
        assert "ValueError" not in raised.value.stderr

    @pytest.mark.parametrize(
        "name,scope,value,expected",
        [
            ("ASSET_UPLOAD_RATE_LIMIT", "asset_upload", None, "60/minute"),
            ("ASSET_UPLOAD_RATE_LIMIT", "asset_upload", "120/hour", "120/hour"),
            # Accepted by 0.8.0, which read the variable raw.
            ("ASSET_UPLOAD_RATE_LIMIT", "asset_upload", " 60/min ", "60/min"),
            ("PAGE_DUPLICATE_RATE_LIMIT", "page_duplicate", None, "30/minute"),
            ("PAGE_DUPLICATE_RATE_LIMIT", "page_duplicate", "5/m", "5/m"),
            ("ISSUE_EXPORT_RATE_LIMIT", "issue_export", None, "10/hour"),
            ("ISSUE_EXPORT_RATE_LIMIT", "issue_export", "2/hour", "2/hour"),
            ("ISSUE_COPY_RATE_LIMIT", "issue_copy", None, "30/hour"),
            ("ISSUE_COPY_RATE_LIMIT", "issue_copy", "5/hour", "5/hour"),
        ],
    )
    def test_the_rate_reaches_the_throttle_rates(self, name, scope, value, expected):
        loaded = _fresh_settings(["REST_FRAMEWORK"], **{name: value})
        assert loaded["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"][scope] == expected


# Every operator-supplied DRF rate, the setting it lands in and its default.
# `REST_FRAMEWORK.<scope>` names a DEFAULT_THROTTLE_RATES entry.
OPERATOR_RATES = [
    ("AUTHENTICATION_RATE_LIMIT", "AUTHENTICATION_RATE_LIMIT", "10/minute"),
    ("ADMIN_WEBAUTHN_OPTIONS_RATE", "ADMIN_WEBAUTHN_OPTIONS_RATE", "10/minute"),
    ("ADMIN_WEBAUTHN_VERIFY_RATE", "ADMIN_WEBAUTHN_VERIFY_RATE", "10/minute"),
    ("ADMIN_WEBAUTHN_REGISTER_RATE", "ADMIN_WEBAUTHN_REGISTER_RATE", "10/minute"),
    ("API_KEY_RATE_LIMIT", "API_KEY_RATE_LIMIT", "60/minute"),
    ("ANON_RATE_LIMIT", "REST_FRAMEWORK.anon", "30/minute"),
    ("INSTANCE_RATE_LIMIT", "REST_FRAMEWORK.instance_read", "300/minute"),
    ("ASSET_UPLOAD_RATE_LIMIT", "REST_FRAMEWORK.asset_upload", "60/minute"),
    ("PAGE_DUPLICATE_RATE_LIMIT", "REST_FRAMEWORK.page_duplicate", "30/minute"),
    ("ISSUE_EXPORT_RATE_LIMIT", "REST_FRAMEWORK.issue_export", "10/hour"),
    ("ISSUE_COPY_RATE_LIMIT", "REST_FRAMEWORK.issue_copy", "30/hour"),
    ("RUNNER_API_USER_READ_RATE", "REST_FRAMEWORK.runner_user_read", "240/minute"),
    ("RUNNER_API_USER_MUTATION_RATE", "REST_FRAMEWORK.runner_user_mutation", "60/minute"),
    ("RUNNER_API_READ_RATE", "REST_FRAMEWORK.runner_read", "120/minute"),
    ("RUNNER_API_MUTATION_RATE", "REST_FRAMEWORK.runner_mutation", "30/minute"),
    ("CALENDAR_CAPACITY_USER_RATE", "CALENDAR_CAPACITY_USER_RATE", "20/minute"),
    ("CALENDAR_CAPACITY_WORKSPACE_RATE", "CALENDAR_CAPACITY_WORKSPACE_RATE", "60/minute"),
    ("TODOIST_IMPORT_PREVIEW_USER_RATE", "TODOIST_IMPORT_PREVIEW_USER_RATE", "10/minute"),
    ("TODOIST_IMPORT_PREVIEW_WORKSPACE_RATE", "TODOIST_IMPORT_PREVIEW_WORKSPACE_RATE", "30/minute"),
    ("TODOIST_IMPORT_EXECUTE_USER_RATE", "TODOIST_IMPORT_EXECUTE_USER_RATE", "3/hour"),
    ("TODOIST_IMPORT_EXECUTE_WORKSPACE_RATE", "TODOIST_IMPORT_EXECUTE_WORKSPACE_RATE", "10/hour"),
    ("PROJECT_DUPLICATE_USER_RATE", "PROJECT_DUPLICATE_USER_RATE", "10/hour"),
    ("PROJECT_DUPLICATE_WORKSPACE_RATE", "PROJECT_DUPLICATE_WORKSPACE_RATE", "30/hour"),
]


# An environment read of a rate-like name: RATE or THROTTLE in it, or a _LIMIT suffix.
RAW_RATE_READ = re.compile(
    r"os\.(?:environ\.get\(|getenv\(|environ\[)\s*[\"']"
    r"([A-Z0-9_]*(?:RATE|THROTTLE)[A-Z0-9_]*|[A-Z0-9_]*_LIMIT)[\"']"
)


def _loaded_rate(name, setting, value):
    if setting.startswith("REST_FRAMEWORK."):
        loaded = _fresh_settings(["REST_FRAMEWORK"], **{name: value})
        return loaded["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"][setting.split(".", 1)[1]]
    return _fresh_settings([setting], **{name: value})[setting]


class TestOperatorRates:
    """Every rate an operator can set is validated at startup (FORK.md row 220).

    AUTHENTICATION_RATE_LIMIT, the God Mode second-factor rates, API_KEY_RATE_LIMIT,
    ANON_RATE_LIMIT and the Runner rates were read raw: a malformed value
    surfaced as a 500 on the first request the throttle saw, not at startup.
    """

    @pytest.mark.parametrize("name,setting,default", OPERATOR_RATES, ids=[row[0] for row in OPERATOR_RATES])
    def test_the_default_is_kept(self, name, setting, default):
        assert _loaded_rate(name, setting, None) == default

    @pytest.mark.parametrize("name,setting,default", OPERATOR_RATES, ids=[row[0] for row in OPERATOR_RATES])
    def test_a_drf_form_that_worked_raw_keeps_working(self, name, setting, default):
        assert _loaded_rate(name, setting, " 25/min ") == "25/min"

    @pytest.mark.parametrize("name,setting,default", OPERATOR_RATES, ids=[row[0] for row in OPERATOR_RATES])
    def test_a_malformed_value_stops_startup(self, name, setting, default):
        # "0/minute" reads as "off" to an operator; DRF would refuse every request.
        with pytest.raises(subprocess.CalledProcessError) as raised:
            _loaded_rate(name, setting, "0/minute")
        assert "ImproperlyConfigured" in raised.value.stderr
        assert name in raised.value.stderr

    @pytest.mark.parametrize("name,setting,default", OPERATOR_RATES, ids=[row[0] for row in OPERATOR_RATES])
    def test_a_count_over_six_digits_stops_startup(self, name, setting, default):
        with pytest.raises(subprocess.CalledProcessError) as raised:
            _loaded_rate(name, setting, "1000000/minute")
        assert "ImproperlyConfigured" in raised.value.stderr
        assert name in raised.value.stderr

    @pytest.mark.parametrize("value", ["", "   "])
    @pytest.mark.parametrize(
        "name,scope,default",
        [("ANON_RATE_LIMIT", "anon", "30/minute"), ("INSTANCE_RATE_LIMIT", "instance_read", "300/minute")],
    )
    def test_an_empty_anonymous_rate_means_the_default(self, name, scope, default, value):
        """What a chart upgraded with --reuse-values passes for a value it does not have."""
        assert _loaded_rate(name, f"REST_FRAMEWORK.{scope}", value) == default

    def test_no_rate_is_read_raw(self):
        """A new rate must go through _rate_setting too.

        Catches `os.environ.get(...)`, `os.getenv(...)` and `os.environ[...]` of
        any name with RATE or THROTTLE in it or ending in _LIMIT, except the
        limits below, which are not DRF rates.
        """
        import pathlib

        not_rates = {
            # Bytes, parsed with int() for the upload size limit.
            "FILE_SIZE_LIMIT",
        }
        plane = pathlib.Path(common.BASE_DIR)
        raw = RAW_RATE_READ
        offenders = sorted(
            f"{path.relative_to(plane)}: {match.group(1)}"
            for path in plane.rglob("*.py")
            if "tests" not in path.parts
            for match in raw.finditer(path.read_text(encoding="utf-8"))
            if match.group(1) not in not_rates
        )
        assert offenders == []

    @pytest.mark.parametrize(
        "line",
        [
            'os.environ.get("NEW_RATE", "1/minute")',
            "os.getenv('OTHER_THROTTLE')",
            'os.environ["SIGNUP_LIMIT"]',
            'os.environ[ "X_RATE_LIMIT" ]',
        ],
    )
    def test_the_raw_read_check_catches_each_form(self, line):
        raw = RAW_RATE_READ
        assert raw.search(line)

    def test_the_throttles_use_the_validated_settings(self):
        from plane.api.rate_limit import ApiKeyRateThrottle
        from plane.authentication import rate_limit

        assert rate_limit.AuthenticationThrottle.rate == settings.AUTHENTICATION_RATE_LIMIT
        assert rate_limit.AdminWebAuthnOptionsThrottle.rate == settings.ADMIN_WEBAUTHN_OPTIONS_RATE
        assert rate_limit.AdminWebAuthnVerifyThrottle.rate == settings.ADMIN_WEBAUTHN_VERIFY_RATE
        assert rate_limit.AdminWebAuthnRegisterThrottle.rate == settings.ADMIN_WEBAUTHN_REGISTER_RATE
        assert ApiKeyRateThrottle.rate == settings.API_KEY_RATE_LIMIT
