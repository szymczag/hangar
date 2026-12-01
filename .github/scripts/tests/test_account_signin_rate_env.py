# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Operators must be able to set the per-account sign-in budgets.

The API reads ACCOUNT_SIGNIN_RATE_LIMIT, ACCOUNT_MAGIC_RATE_LIMIT,
ADMIN_SIGNIN_RATE_LIMIT, ACCOUNT_RESET_RATE_LIMIT, PASSWORD_RESET_RATE_LIMIT and
SESSION_PASSWORD_RATE_LIMIT through the validated settings. The published
`docker-compose.yml` has no `env_file`, so a value set in `plane.env` reaches
the API only through the shared `x-app-env` anchor; the all-in-one image
exports its `plane.env`, which starts from its `variables.env`.
"""

import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMMUNITY = REPOSITORY_ROOT / "deployments" / "cli" / "community"
AIO = REPOSITORY_ROOT / "deployments" / "aio" / "community"
API = REPOSITORY_ROOT / "apps" / "api"
# Budgets per submitted email, read by account_throttle.BUDGETS.
BUDGET_RATES = {
    "ACCOUNT_SIGNIN_RATE_LIMIT": "20/hour",
    "ACCOUNT_MAGIC_RATE_LIMIT": "30/hour",
    "ADMIN_SIGNIN_RATE_LIMIT": "10/hour",
    "ACCOUNT_RESET_RATE_LIMIT": "5/hour",
}
# The in-session budget (account_throttle) and the reset-link limit (rate_limit).
OTHER_RATES = {
    "SESSION_PASSWORD_RATE_LIMIT": "10/hour",
    "PASSWORD_RESET_RATE_LIMIT": "10/minute",
}
RATES = {**BUDGET_RATES, **OTHER_RATES}


class AccountSignInRateEnvTest(unittest.TestCase):
    def test_settings_read_each_name_with_the_documented_default(self):
        settings = (API / "plane" / "settings" / "common.py").read_text()
        for name, default in RATES.items():
            with self.subTest(name=name):
                self.assertIn(f'{name} = _rate_setting("{name}", "{default}")', settings)

    def test_the_budgets_read_the_settings(self):
        throttle = (API / "plane" / "authentication" / "account_throttle.py").read_text()
        for name in BUDGET_RATES:
            with self.subTest(name=name):
                self.assertIn(f'"{name}")', throttle)
        self.assertIn('SESSION_PASSWORD_SETTING = "SESSION_PASSWORD_RATE_LIMIT"', throttle)
        self.assertIn("getattr(settings, setting)", throttle)
        self.assertNotIn("os.environ", throttle)
        rate_limit = (API / "plane" / "authentication" / "rate_limit.py").read_text()
        self.assertIn("rate = settings.PASSWORD_RESET_RATE_LIMIT", rate_limit)

    def test_the_shared_app_environment_passes_them_with_those_defaults(self):
        compose = (COMMUNITY / "docker-compose.yml").read_text()
        anchor = compose[compose.index("x-app-env: &app-env") :]
        anchor = anchor[: anchor.index("\n\n")]
        for name, default in RATES.items():
            with self.subTest(name=name):
                self.assertIn(f"  {name}: ${{{name}:-{default}}}", anchor.splitlines())

    def test_the_templates_carry_the_defaults(self):
        for path in (COMMUNITY / "variables.env", AIO / "variables.env", API / ".env.example"):
            lines = path.read_text().splitlines()
            for name, default in RATES.items():
                with self.subTest(path=path.relative_to(REPOSITORY_ROOT), name=name):
                    self.assertTrue(
                        f"{name}={default}" in lines or f'{name}="{default}"' in lines,
                        f"{path} does not offer {name}",
                    )

    def test_the_test_stack_raises_them_like_the_per_address_limit(self):
        lines = (REPOSITORY_ROOT / "docker-compose-test.yml").read_text().splitlines()
        for name in RATES:
            with self.subTest(name=name):
                self.assertIn(f"      {name}: 10000/minute", lines)


if __name__ == "__main__":
    unittest.main()
