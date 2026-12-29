# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Compose and Swarm operators must be able to set the upload rate limits.

The API reads ASSET_UPLOAD_RATE_LIMIT for the per-user upload budget every
upload endpoint shares, PAGE_DUPLICATE_RATE_LIMIT for page duplicates,
ISSUE_EXPORT_RATE_LIMIT for work item exports and ISSUE_COPY_RATE_LIMIT for
copies of a work item with its sub-work items.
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

# (environment variable, throttle scope, default)
RATES = [
    ("ASSET_UPLOAD_RATE_LIMIT", "asset_upload", "60/minute"),
    ("PAGE_DUPLICATE_RATE_LIMIT", "page_duplicate", "30/minute"),
    ("ISSUE_EXPORT_RATE_LIMIT", "issue_export", "10/hour"),
    ("ISSUE_COPY_RATE_LIMIT", "issue_copy", "30/hour"),
]


class AssetUploadRateEnvTest(unittest.TestCase):
    def test_settings_read_the_name_with_the_documented_default(self):
        settings = SETTINGS_PATH.read_text()
        for name, scope, default in RATES:
            with self.subTest(name=name):
                self.assertIn(f'"{scope}": _rate_setting("{name}", "{default}")', settings)

    def test_the_shared_app_environment_passes_it_with_that_default(self):
        compose = COMPOSE_PATH.read_text()
        anchor = compose[compose.index("x-app-env: &app-env") :]
        anchor = anchor[: anchor.index("\n\n")]
        for name, _, default in RATES:
            with self.subTest(name=name):
                self.assertIn(f"  {name}: ${{{name}:-{default}}}", anchor.splitlines())

    def test_the_api_receives_the_shared_app_environment(self):
        compose = COMPOSE_PATH.read_text()
        block = re.search(r"^  api:\n(.*?)(?=^  \S|\Z)", compose, re.DOTALL | re.MULTILINE)
        self.assertIsNotNone(block)
        self.assertRegex(block.group(1), r"<<: \[\*app-env")

    def test_the_template_carries_the_default(self):
        lines = VARIABLES_PATH.read_text().splitlines()
        for name, _, default in RATES:
            with self.subTest(name=name):
                self.assertIn(f"{name}={default}", lines)


if __name__ == "__main__":
    unittest.main()
