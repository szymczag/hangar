# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Compose and Swarm operators must be able to set ASSET_UPLOAD_RATE_LIMIT.

The API reads it for the per-user upload budget every upload endpoint shares.
The published `docker-compose.yml` has no `env_file`, so a value set in
`plane.env` reaches the API only through the shared `x-app-env` anchor. These
tests pin the passthrough with the API's own default, the template entry, and
that the name is the one the settings read.
"""

import re
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMMUNITY = REPOSITORY_ROOT / "deployments" / "cli" / "community"
COMPOSE_PATH = COMMUNITY / "docker-compose.yml"
VARIABLES_PATH = COMMUNITY / "variables.env"
SETTINGS_PATH = REPOSITORY_ROOT / "apps" / "api" / "plane" / "settings" / "common.py"

NAME = "ASSET_UPLOAD_RATE_LIMIT"
DEFAULT = "60/minute"


class AssetUploadRateEnvTest(unittest.TestCase):
    def test_settings_read_the_name_with_the_documented_default(self):
        settings = SETTINGS_PATH.read_text()
        self.assertIn(f'"asset_upload": os.environ.get("{NAME}", "{DEFAULT}")', settings)

    def test_the_shared_app_environment_passes_it_with_that_default(self):
        compose = COMPOSE_PATH.read_text()
        anchor = compose[compose.index("x-app-env: &app-env") :]
        anchor = anchor[: anchor.index("\n\n")]
        self.assertIn(f"  {NAME}: ${{{NAME}:-{DEFAULT}}}", anchor.splitlines())

    def test_the_api_receives_the_shared_app_environment(self):
        compose = COMPOSE_PATH.read_text()
        block = re.search(r"^  api:\n(.*?)(?=^  \S|\Z)", compose, re.DOTALL | re.MULTILINE)
        self.assertIsNotNone(block)
        self.assertRegex(block.group(1), r"<<: \[\*app-env")

    def test_the_template_carries_the_default(self):
        self.assertIn(f"{NAME}={DEFAULT}", VARIABLES_PATH.read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
