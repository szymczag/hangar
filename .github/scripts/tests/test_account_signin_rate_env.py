# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Operators must be able to set the per-account sign-in budget.

The API reads ACCOUNT_SIGNIN_RATE_LIMIT through the validated settings. The
published `docker-compose.yml` has no `env_file`, so a value set in `plane.env`
reaches the API only through the shared `x-app-env` anchor; the all-in-one image
exports its `plane.env`, which starts from its `variables.env`.
"""

import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMMUNITY = REPOSITORY_ROOT / "deployments" / "cli" / "community"
AIO = REPOSITORY_ROOT / "deployments" / "aio" / "community"
API = REPOSITORY_ROOT / "apps" / "api"
NAME = "ACCOUNT_SIGNIN_RATE_LIMIT"
DEFAULT = "20/hour"


class AccountSignInRateEnvTest(unittest.TestCase):
    def test_settings_read_the_name_with_the_documented_default(self):
        settings = (API / "plane" / "settings" / "common.py").read_text()
        self.assertIn(f'{NAME} = _rate_setting("{NAME}", "{DEFAULT}")', settings)

    def test_the_throttle_reads_the_setting(self):
        throttle = (API / "plane" / "authentication" / "account_throttle.py").read_text()
        self.assertIn(f"return settings.{NAME}", throttle)
        self.assertNotIn("os.environ", throttle)

    def test_the_shared_app_environment_passes_it_with_that_default(self):
        compose = (COMMUNITY / "docker-compose.yml").read_text()
        anchor = compose[compose.index("x-app-env: &app-env") :]
        anchor = anchor[: anchor.index("\n\n")]
        self.assertIn(f"  {NAME}: ${{{NAME}:-{DEFAULT}}}", anchor.splitlines())

    def test_the_templates_carry_the_default(self):
        for path in (COMMUNITY / "variables.env", AIO / "variables.env", API / ".env.example"):
            with self.subTest(path=path.relative_to(REPOSITORY_ROOT)):
                lines = path.read_text().splitlines()
                self.assertTrue(
                    f"{NAME}={DEFAULT}" in lines or f'{NAME}="{DEFAULT}"' in lines,
                    f"{path} does not offer {NAME}",
                )

    def test_the_test_stack_raises_it_like_the_per_address_limit(self):
        compose = (REPOSITORY_ROOT / "docker-compose-test.yml").read_text()
        self.assertIn(f"      {NAME}: 10000/minute", compose.splitlines())


if __name__ == "__main__":
    unittest.main()
