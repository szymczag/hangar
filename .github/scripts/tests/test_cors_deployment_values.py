# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The CORS_ALLOWED_ORIGINS templates the bundled deployments write (FORK.md row 226).

The API refuses at startup any entry that is not an origin. The API test
plane/tests/unit/settings/test_cors_settings.py (TestBundledDeploymentValues)
parses the values these templates produce; it cannot read files outside
apps/api, so these tests pin the templates it assumes.
"""

import re
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
AIO_START = REPOSITORY_ROOT / "deployments" / "aio" / "community" / "start.sh"
AIO_VARIABLES = REPOSITORY_ROOT / "deployments" / "aio" / "community" / "variables.env"
COMPOSE_VARIABLES = REPOSITORY_ROOT / "deployments" / "cli" / "community" / "variables.env"
COMPOSE_FILE = REPOSITORY_ROOT / "deployments" / "cli" / "community" / "docker-compose.yml"
HELM_HELPERS = REPOSITORY_ROOT / "charts" / "hangar" / "templates" / "_helpers.tpl"
HELM_CONFIGMAP = REPOSITORY_ROOT / "charts" / "hangar" / "templates" / "configmap.yaml"
HELM_SCHEMA = REPOSITORY_ROOT / "charts" / "hangar" / "values.schema.json"
ENV_EXAMPLE = REPOSITORY_ROOT / "apps" / "api" / ".env.example"


def _setting(path: Path, name: str) -> list[str]:
    return re.findall(rf"^{name}=(.*)$", path.read_text(encoding="utf-8"), re.MULTILINE)


class TestCorsDeploymentTemplates(unittest.TestCase):
    def test_all_in_one_writes_http_and_https_of_domain_name(self):
        text = AIO_START.read_text(encoding="utf-8")
        self.assertIn('update_env_value "CORS_ALLOWED_ORIGINS" "http://$DOMAIN_NAME,https://$DOMAIN_NAME"', text)
        self.assertEqual(_setting(AIO_VARIABLES, "CORS_ALLOWED_ORIGINS"), ["http://localhost"])

    def test_compose_and_swarm_template(self):
        self.assertEqual(_setting(COMPOSE_VARIABLES, "CORS_ALLOWED_ORIGINS"), ["http://${APP_DOMAIN}"])
        self.assertIn("CORS_ALLOWED_ORIGINS: ${CORS_ALLOWED_ORIGINS}", COMPOSE_FILE.read_text(encoding="utf-8"))

    def test_helm_public_origin(self):
        helpers = HELM_HELPERS.read_text(encoding="utf-8")
        self.assertIn('printf "%s://%s" .Values.publicUrl.scheme .Values.publicUrl.host', helpers)
        configmap = HELM_CONFIGMAP.read_text(encoding="utf-8")
        self.assertIn('CORS_ALLOWED_ORIGINS: {{ include "hangar.publicOrigin" . | quote }}', configmap)
        schema = HELM_SCHEMA.read_text(encoding="utf-8")
        # Scheme and host forms TestBundledDeploymentValues parses.
        self.assertIn('"scheme": { "type": "string", "enum": ["https", "http"] }', schema)
        self.assertIn('"host": { "type": "string", "minLength": 1, "pattern": "^[A-Za-z0-9.-]+$" }', schema)

    def test_development_example(self):
        self.assertEqual(
            _setting(ENV_EXAMPLE, "CORS_ALLOWED_ORIGINS"),
            ['"http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:3100"'],
        )


if __name__ == "__main__":
    unittest.main()
