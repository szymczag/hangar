# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The per-account sign-in budget and the NUM_PROXIES startup warning (FORK.md).

Both are read when the settings module is imported, so each case imports it in
a fresh interpreter.
"""

import os
import subprocess
import sys

import pytest

from plane.settings import common
from plane.tests.unit.settings.test_security_settings import _fresh_settings

pytestmark = pytest.mark.unit

WARNING = "NUM_PROXIES is not set"


def _import_production(**environment):
    env = {key: value for key, value in os.environ.items() if key not in environment}
    env.update({key: value for key, value in environment.items() if value is not None})
    env["DJANGO_SETTINGS_MODULE"] = "plane.settings.production"
    return subprocess.run(
        [sys.executable, "-c", "import plane.settings.production"],
        cwd=os.path.dirname(common.BASE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


RATES = {
    "ACCOUNT_SIGNIN_RATE_LIMIT": "20/hour",
    "ACCOUNT_MAGIC_RATE_LIMIT": "30/hour",
    "ADMIN_SIGNIN_RATE_LIMIT": "10/hour",
    "ACCOUNT_RESET_RATE_LIMIT": "5/hour",
    "PASSWORD_RESET_RATE_LIMIT": "10/minute",
    "SESSION_PASSWORD_RATE_LIMIT": "10/hour",
}


class TestAccountSignInRates:
    @pytest.mark.parametrize("name,default", sorted(RATES.items()))
    def test_the_default(self, name, default):
        assert _fresh_settings([name], **{name: None}) == {name: default}

    @pytest.mark.parametrize("name", sorted(RATES))
    def test_an_operator_value_is_used(self, name):
        assert _fresh_settings([name], **{name: " 5/day "}) == {name: "5/day"}

    @pytest.mark.parametrize("name", sorted(RATES))
    @pytest.mark.parametrize("value", ["0/hour", "-1/hour", "unlimited", "20", "20/fortnight", ""])
    def test_a_malformed_value_stops_the_settings_from_loading(self, name, value):
        with pytest.raises(subprocess.CalledProcessError) as raised:
            _fresh_settings([name], **{name: value})
        assert "ImproperlyConfigured" in raised.value.stderr
        assert name in raised.value.stderr


class TestNumProxiesWarning:
    def test_production_warns_when_it_is_unset(self):
        completed = _import_production(NUM_PROXIES=None)
        assert WARNING in completed.stderr
        assert "ACCOUNT_SIGNIN_RATE_LIMIT" in completed.stderr
        assert "docs/sign-in-rate-limits.md" in completed.stderr

    def test_an_invalid_value_stops_startup_instead_of_warning(self):
        with pytest.raises(subprocess.CalledProcessError) as raised:
            _import_production(NUM_PROXIES="many")
        assert "ImproperlyConfigured" in raised.value.stderr
        assert WARNING not in raised.value.stderr

    @pytest.mark.parametrize("value", ["0", "1", "2"])
    def test_production_is_quiet_when_it_is_set(self, value):
        assert WARNING not in _import_production(NUM_PROXIES=value).stderr

    def test_the_warning_changes_nothing(self):
        loaded = _fresh_settings(["REST_FRAMEWORK"], NUM_PROXIES=None)
        assert "NUM_PROXIES" not in loaded["REST_FRAMEWORK"]
