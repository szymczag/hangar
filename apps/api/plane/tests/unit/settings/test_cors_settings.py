# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Cross-origin access fails closed (FORK.md row 226).

The settings are read when the module is imported. Every combination the tests
need is evaluated in one fresh interpreter, which executes the settings modules
for each case into new module objects, with only the variables under test set;
starting an interpreter per case made the suite too slow for CI. A new module
object per case, rather than importlib.reload, keeps a name one case assigned
conditionally from showing up in the next (FORK.md row 227).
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
    # Assigned only with ENABLE_READ_REPLICA=1: proves each case starts afresh.
    "DATABASE_ROUTERS",
    "THROTTLE_IPV6_PREFIX",
]
CLEARED = [
    "CORS_ALLOWED_ORIGINS",
    "DEBUG",
    "WEB_URL",
    "APP_BASE_URL",
    "ADMIN_BASE_URL",
    "SPACE_BASE_URL",
    "LIVE_BASE_URL",
    "ENABLE_READ_REPLICA",
    "THROTTLE_IPV6_PREFIX",
]
LOCALHOST = common.LOCAL_DEVELOPMENT_CORS_ORIGIN_REGEXES
MODULES = ["plane.settings.common", "plane.settings.production", "plane.settings.local"]

# Runs in the child interpreter: for each case, reset the environment, re-execute
# common.py (and the settings module on top of it), and record the values or
# the error that stopped it.
_EVALUATE = """
import importlib.util, json, os, sys
cases = json.loads(sys.stdin.read())
cleared = json.loads(sys.argv[1])
names = json.loads(sys.argv[2])
base = {key: value for key, value in os.environ.items() if key not in cleared}
import plane.settings


def execute(name):
    # A new module object, installed where 'from .common import *' finds it, so
    # nothing a previous case set survives into this one.
    spec = importlib.util.find_spec(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


results = []
for module, environment in cases:
    os.environ.clear()
    os.environ.update(base)
    os.environ.update(environment)
    try:
        loaded = execute("plane.settings.common")
        if module != "plane.settings.common":
            loaded = execute(module)
        values = {name: getattr(loaded, name) for name in names if hasattr(loaded, name)}
        results.append({"values": values})
    except Exception as error:
        results.append({"error": f"{type(error).__name__}: {error}"})
print(json.dumps(results))
"""

_CASES = []
_RESULTS = {}


def _key(module, environment):
    return (module, tuple(sorted((k, v) for k, v in environment.items() if v is not None)))


def _register(module="plane.settings.common", **environment):
    key = _key(module, environment)
    if key not in _CASES:
        _CASES.append(key)
    return key


def _evaluate_all():
    completed = subprocess.run(
        [sys.executable, "-c", _EVALUATE, json.dumps(CLEARED), json.dumps(NAMES)],
        input=json.dumps([[module, dict(environment)] for module, environment in _CASES]),
        cwd=os.path.dirname(common.BASE_DIR),
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "plane.settings.common"},
        capture_output=True,
        text=True,
        check=True,
    )
    results = json.loads(completed.stdout.strip().splitlines()[-1])
    _RESULTS.update(zip(_CASES, results))


def _result(module, environment):
    key = _key(module, environment)
    assert key in _CASES, f"case not registered at import: {key}"
    if key not in _RESULTS:
        _evaluate_all()
    return _RESULTS[key]


def _settings(module="plane.settings.common", **environment):
    result = _result(module, environment)
    assert "values" in result, result.get("error")
    return result["values"]


def _refused(module="plane.settings.common", **environment):
    result = _result(module, environment)
    assert "error" in result, result
    assert result["error"].startswith("ImproperlyConfigured")
    return result["error"]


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
            LIVE_BASE_URL="https://live.example.com",
        )
        # The live server serves no page, so its URL is not an allowed origin.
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

    def test_only_live_base_url_allows_nothing(self):
        assert _settings(LIVE_BASE_URL="https://live.example.com")["CORS_ALLOWED_ORIGINS"] == []


class TestOnlyLocalSettingsUseAPattern:
    @pytest.mark.parametrize("module", ["plane.settings.common", "plane.settings.production"])
    @pytest.mark.parametrize("debug", [None, "0", "1", "2"])
    @pytest.mark.parametrize("origins", [None, "", "https://hangar.example.com"])
    def test_no_pattern_outside_local_settings(self, module, debug, origins):
        loaded = _settings(module, DEBUG=debug, CORS_ALLOWED_ORIGINS=origins)
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == []
        assert not _allows(loaded, "http://localhost:3000")


class TestDebug:
    def test_local_settings_allow_localhost_on_any_port_without_a_list(self):
        loaded = _settings("plane.settings.local", DEBUG=None)
        assert loaded["CORS_ALLOWED_ORIGIN_REGEXES"] == LOCALHOST
        for origin in ("http://localhost:3000", "http://127.0.0.1:3001", "https://localhost", "http://[::1]:3002"):
            assert _allows(loaded, origin), origin
        for origin in (
            "http://localhost.example.com",
            "http://evil.localhost",
            "http://localhost:3000.example",
            "http://localhost:3000\n",
            "http://localhost\n",
        ):
            assert not _allows(loaded, origin), repr(origin)
        assert loaded["CSRF_TRUSTED_ORIGINS"] == []

    def test_the_pattern_is_anchored_with_backslash_z(self):
        assert all(pattern.startswith("^") and pattern.endswith("\\Z") for pattern in LOCALHOST)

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
            ("http://[2001:DB8:0:0::1]:8080", "http://[2001:db8::1]:8080"),
            ("http://192.0.2.10", "http://192.0.2.10"),
            ("http://hangar.example.com:080", "http://hangar.example.com"),
            ("https://hangar.example.com.", "https://hangar.example.com."),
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
    # Forms a browser serialises differently from the entry.
    "http://[fe80::1%25eth0]",
    "http://[fe80::1%eth0]:3000",
    "http://[::ffff:192.0.2.10]",
    "http://[::ffff:c000:20a]",
    "http://127.1",
    "http://0x7f.0.0.1",
    "http://0177.0.0.1",
    "http://192.0.2.010",
    "http://example.123",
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


class TestEachCaseStartsAfresh:
    """A name one case assigns conditionally is absent from the next case."""

    @pytest.mark.parametrize("module", ["plane.settings.common", "plane.settings.production"])
    def test_a_conditional_name_does_not_leak_into_the_next_case(self, module):
        assigned = _key(module, {"ENABLE_READ_REPLICA": "1"})
        following = _key(module, {"ENABLE_READ_REPLICA": "0"})
        # Evaluated one after the other in the same interpreter.
        assert _CASES.index(following) == _CASES.index(assigned) + 1
        assert _settings(module, ENABLE_READ_REPLICA="1")["DATABASE_ROUTERS"] == [
            "plane.utils.core.dbrouters.ReadReplicaRouter"
        ]
        assert "DATABASE_ROUTERS" not in _settings(module, ENABLE_READ_REPLICA="0")


THROTTLE_IPV6_PREFIX_INVALID = ["0", "32", "47", "129", "-64", "+64", "64.0", "sixty", "/64"]


class TestThrottleIpv6PrefixAtStartup:
    """The real settings modules refuse an invalid THROTTLE_IPV6_PREFIX (FORK.md row 227)."""

    @pytest.mark.parametrize("module", MODULES)
    @pytest.mark.parametrize("value", THROTTLE_IPV6_PREFIX_INVALID)
    def test_an_invalid_prefix_stops_startup(self, module, value):
        error = _refused(module, THROTTLE_IPV6_PREFIX=value)
        assert "THROTTLE_IPV6_PREFIX must be empty or an integer from 48 to 128" in error

    @pytest.mark.parametrize("module", MODULES)
    @pytest.mark.parametrize("value, expected", [(None, 64), ("", 64), ("48", 48), ("128", 128)])
    def test_a_valid_prefix_is_applied(self, module, value, expected):
        assert _settings(module, THROTTLE_IPV6_PREFIX=value)["THROTTLE_IPV6_PREFIX"] == expected


class TestBundledDeploymentValues:
    """Each value a bundled deployment writes parses unchanged (FORK.md row 226).

    The templates are pinned in .github/scripts/tests/test_cors_deployment_values.py:
    AIO deployments/aio/community/start.sh writes ``http://$DOMAIN_NAME,https://$DOMAIN_NAME``,
    Compose and Swarm deployments/cli/community/variables.env ``http://${APP_DOMAIN}``,
    and Helm charts/hangar/templates/_helpers.tpl ``publicOrigin`` ``<scheme>://<host>``.
    """

    @pytest.fixture
    def parse(self, monkeypatch):
        def _parse(value):
            monkeypatch.setenv("CORS_ALLOWED_ORIGINS", value)
            return common._origin_list_setting("CORS_ALLOWED_ORIGINS")

        return _parse

    @pytest.mark.parametrize(
        "domain_name",
        [
            "localhost",
            "hangar.example.com",
            "hangar.example.com:8080",
            "192.0.2.10",
            "192.0.2.10:8080",
            "hangar.example.com.",
        ],
    )
    def test_all_in_one(self, parse, domain_name):
        value = f"http://{domain_name},https://{domain_name}"
        assert parse(value) == [f"http://{domain_name}", f"https://{domain_name}"]

    @pytest.mark.parametrize("app_domain", ["localhost", "hangar.example.com", "192.0.2.10"])
    def test_compose_and_swarm(self, parse, app_domain):
        assert parse(f"http://{app_domain}") == [f"http://{app_domain}"]

    @pytest.mark.parametrize("scheme", ["https", "http"])
    @pytest.mark.parametrize("host", ["hangar.example.com", "hangar-01.internal.example", "192.0.2.10"])
    def test_helm_public_origin(self, parse, scheme, host):
        assert parse(f"{scheme}://{host}") == [f"{scheme}://{host}"]

    def test_helm_host_in_capitals_is_lowercased_as_the_browser_sends_it(self, parse):
        assert parse("https://Hangar.Example.COM") == ["https://hangar.example.com"]

    def test_the_variables_env_template_uninterpolated_is_refused(self, parse):
        with pytest.raises(Exception, match="CORS_ALLOWED_ORIGINS entry 1"):
            parse("http://${APP_DOMAIN}")

    @pytest.mark.parametrize("value", ["http://vr-edge,http://localhost:8100", "http://vr-edge"])
    def test_visual_regression_stack(self, parse, value):
        assert parse(value) == value.split(",")

    def test_development_env_example(self, parse):
        value = "http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:3100"
        assert parse(value) == value.split(",")


# Every settings combination the tests above read, registered at import so one
# interpreter evaluates them all.
for _module in MODULES:
    for _debug in (None, "0", "1"):
        for _origins in (None, "", "https://hangar.example.com"):
            _register(_module, DEBUG=_debug, CORS_ALLOWED_ORIGINS=_origins)
for _module in MODULES[:2]:
    for _origins in (None, "", " , ,"):
        _register(_module, DEBUG="0", CORS_ALLOWED_ORIGINS=_origins)
    for _debug in (None, "0", "1", "2"):
        for _origins in (None, "", "https://hangar.example.com"):
            _register(_module, DEBUG=_debug, CORS_ALLOWED_ORIGINS=_origins)
    for _value in ("*", "null", "https://hangar.example.com/app", "https://*.example.com"):
        _register(_module, CORS_ALLOWED_ORIGINS=f"https://hangar.example.com,{_value}")
_register(CORS_ALLOWED_ORIGINS=None)
_register(
    "plane.settings.production",
    WEB_URL="https://hangar.example.com/",
    APP_BASE_URL="https://hangar.example.com",
    ADMIN_BASE_URL="https://admin.example.com:8443/god-mode/",
    SPACE_BASE_URL="https://boards.example.com",
    LIVE_BASE_URL="https://live.example.com",
)
_register("plane.settings.production", DEBUG="0", WEB_URL="https://hangar.example.com")
_register(LIVE_BASE_URL="https://live.example.com")
_register("plane.settings.local", DEBUG=None)
_register("plane.settings.local", CORS_ALLOWED_ORIGINS="http://localhost:3000")
_register("plane.settings.local", DEBUG="0")
_register(
    "plane.settings.production",
    CORS_ALLOWED_ORIGINS=" HTTPS://Hangar.Example.com/ ,http://hangar.example.com:80,"
    "https://hangar.example.com,http://10.0.0.1:8080,http://[2001:DB8::1]:3000,",
    WEB_URL="https://other.example.com",
)
_register(CORS_ALLOWED_ORIGINS="https://a.example.com,https://b.example.com/path,https://c.example.com")
_register(CORS_ALLOWED_ORIGINS="https://user:hunter2@hangar.example.com")
for _value in INVALID:
    _register(CORS_ALLOWED_ORIGINS=_value)
_register(WEB_URL="not a url", ADMIN_BASE_URL="ftp://files.example.com")
for _module in MODULES[:2]:
    _register(_module, ENABLE_READ_REPLICA="1")
    _register(_module, ENABLE_READ_REPLICA="0")
for _module in MODULES:
    for _value in THROTTLE_IPV6_PREFIX_INVALID + [None, "", "48", "128"]:
        _register(_module, THROTTLE_IPV6_PREFIX=_value)
