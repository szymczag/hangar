# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The Compose asset must pass through the settings a deployment has to reach.

`x-app-env` in the published `docker-compose.yml` is the entire environment the
API containers receive — there is no `env_file` — so a variable an operator sets
in `variables.env` and that nothing forwards is silently ignored. That is how
`ADMIN_WEBAUTHN_REQUIRED` shipped in rc.30 unreachable: the documented way to
recover a console nobody can sign in to could not be set on Compose or Swarm,
which downloads the same file.

These tests compare the settings module against the asset, so a new
operator-facing variable cannot be added on one side alone.
"""

import re
from pathlib import Path
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_PATH = REPOSITORY_ROOT / "deployments" / "cli" / "community" / "docker-compose.yml"
VARIABLES_PATH = REPOSITORY_ROOT / "deployments" / "cli" / "community" / "variables.env"
SETTINGS_PATH = REPOSITORY_ROOT / "apps" / "api" / "plane" / "settings" / "common.py"

# Prefixes whose settings configure how administrators reach the console. A
# deployment that cannot set these cannot be recovered from the outside.
CONSOLE_PREFIXES = ("WEBAUTHN_", "ADMIN_2FA_", "ADMIN_WEBAUTHN_")

# Outbound mail settings an operator owns. `EMAIL_DELIVERY_V2_ENABLED` shipped
# unreachable the same way `ADMIN_WEBAUTHN_REQUIRED` had: set in variables.env,
# forwarded by nothing, and silently ignored -- which left encrypted notification
# mail impossible to switch on and gave no indication why.
MAIL_PREFIXES = ("EMAIL_", "SMTP_")

# Amazon SES delivery is the chart's path. This deployment does not offer it, so
# its settings are deliberately absent rather than forgotten, and requiring them
# here would mean forwarding credentials the Compose stack has no use for.
MAIL_PREFIXES_NOT_OFFERED_HERE = ("EMAIL_SES_", "EMAIL_EVENTS_")

# Not every setting is read through os.environ.get: the retention windows go
# through a helper, and a name this pattern cannot see is a name the checks below
# cannot protect. EMAIL_LOG_RETENTION_DAYS was unreachable on Compose for exactly
# that reason.
_ENV_READ = re.compile(r"(?:os\.environ\.get|_retention_days)\(\s*\"([A-Z0-9_]+)\"")


class ComposeEnvironmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compose = COMPOSE_PATH.read_text(encoding="utf-8")
        cls.variables = VARIABLES_PATH.read_text(encoding="utf-8")
        cls.settings = SETTINGS_PATH.read_text(encoding="utf-8")

    def console_settings(self):
        return sorted(
            {
                name
                for name in _ENV_READ.findall(self.settings)
                if name.startswith(CONSOLE_PREFIXES)
            }
        )

    def test_the_settings_that_gate_console_access_are_forwarded(self):
        missing = [name for name in self.console_settings() if f"  {name}:" not in self.compose]

        self.assertEqual(
            missing,
            [],
            "docker-compose.yml does not forward these to the API containers, so setting "
            f"them has no effect: {missing}",
        )

    def mail_settings(self):
        return sorted(
            {
                name
                for name in _ENV_READ.findall(self.settings)
                if name.startswith(MAIL_PREFIXES) and not name.startswith(MAIL_PREFIXES_NOT_OFFERED_HERE)
            }
        )

    def test_the_mail_settings_an_operator_owns_are_forwarded(self):
        missing = [name for name in self.mail_settings() if f"  {name}:" not in self.compose]

        self.assertEqual(
            missing,
            [],
            "docker-compose.yml does not forward these to the API containers, so an operator "
            f"setting them in variables.env would be silently ignored: {missing}",
        )

    def test_the_mail_settings_this_deployment_omits_are_omitted_on_purpose(self):
        """If SES ever works here, this fails and the exclusion gets revisited."""
        offered = [name for name in _ENV_READ.findall(self.settings) if name.startswith(MAIL_PREFIXES_NOT_OFFERED_HERE)]
        forwarded = sorted({name for name in offered if f"  {name}:" in self.compose})

        self.assertEqual(
            forwarded,
            [],
            "These SES settings are now forwarded by the Compose deployment. That may be "
            f"correct, but MAIL_PREFIXES_NOT_OFFERED_HERE still calls them unsupported: {forwarded}",
        )

    def test_the_recovery_switch_is_documented_where_an_operator_looks(self):
        """An escape hatch nobody knows about is not an escape hatch."""
        self.assertIn("ADMIN_WEBAUTHN_REQUIRED=", self.variables)

    def test_compose_has_no_env_file_that_would_make_this_check_moot(self):
        """If this ever fails, the tests above are checking the wrong thing.

        A service reading variables.env wholesale would forward everything, and
        an explicit list would no longer be the contract.
        """
        self.assertNotIn("env_file", self.compose)

    def test_the_tuning_settings_variables_env_offers_are_forwarded_from_it(self):
        """GUNICORN_WORKERS was a constant and AUTHENTICATION_RATE_LIMIT was absent.

        Both are listed in variables.env, so an operator who changed them saw no
        effect. Each must reach the API from the environment, with the same
        default variables.env ships (upstream makeplane/plane#10264).
        """
        variables = dict(
            line.split("=", 1)
            for line in self.variables.splitlines()
            if "=" in line and not line.startswith("#")
        )
        for name in (
            "GUNICORN_WORKERS",
            "API_DATABASE_POOL_SIZE",
            "CELERY_WORKER_CONCURRENCY",
            "EMAIL_WORKER_CONCURRENCY",
            "EXTERNAL_WORKER_CONCURRENCY",
            "AUTHENTICATION_RATE_LIMIT",
            "ANON_RATE_LIMIT",
            "INSTANCE_RATE_LIMIT",
        ):
            with self.subTest(name=name):
                self.assertIn(name, variables)
                forwarded = re.search(rf"^  {name}: (.+)$", self.compose, re.MULTILINE)
                self.assertIsNotNone(forwarded, f"docker-compose.yml does not forward {name}")
                self.assertEqual(forwarded.group(1), f"${{{name}:-{variables[name]}}}")

    def test_the_api_is_told_where_live_is(self):
        """Without LIVE_BASE_URL the API skips converting copied descriptions, silently.

        It must be in x-app-env, the environment every API container receives,
        and default to the stack's own Live service, which listens on 3000.
        """
        app_env = re.search(r"^x-app-env: &app-env\n((?:  .*\n|\s*\n)+)", self.compose, re.MULTILINE)
        self.assertIsNotNone(app_env)
        self.assertIn("  LIVE_BASE_URL: ${LIVE_BASE_URL:-http://live:3000}\n", app_env.group(1))
        caddyfile = (REPOSITORY_ROOT / "apps" / "proxy" / "Caddyfile.ce").read_text(encoding="utf-8")
        self.assertIn("reverse_proxy /live/* live:3000", caddyfile)
        for service in ("api", "worker", "external-worker", "import-worker", "mail-worker", "beat-worker", "migrator"):
            with self.subTest(service=service):
                block = re.search(rf"^  {re.escape(service)}:\n((?:    .*\n|\s*\n)+)", self.compose, re.MULTILINE)
                self.assertIsNotNone(block)
                self.assertRegex(block.group(1), r"<<: \[\*app-env[,\]]")
        self.assertIn("LIVE_BASE_URL", self.settings)

    def test_slow_tasks_go_to_a_queue_that_has_a_worker(self):
        """FORK.md row 321: the setting without the worker delays every webhook by hours.

        So the setting is a constant that plane.env cannot change, next to a
        service that reads the queue.
        """
        self.assertIn('\n  EXTERNAL_QUEUE_ENABLED: "1"\n', self.compose)
        self.assertNotIn("EXTERNAL_QUEUE_ENABLED", self.variables)
        block = re.search(r"^  external-worker:\n((?:    .*\n|\s*\n)+)", self.compose, re.MULTILINE).group(1)
        self.assertIn("      HANGAR_WORKER_QUEUE: external\n", block)
        self.assertIn("command: ./bin/docker-entrypoint-worker.sh", block)

    def test_the_authentication_rate_limit_is_the_one_the_api_reads(self):
        api = REPOSITORY_ROOT / "apps" / "api" / "plane"
        settings = (api / "settings" / "common.py").read_text(encoding="utf-8")
        rate_limit = (api / "authentication" / "rate_limit.py").read_text(encoding="utf-8")
        self.assertIn('_rate_setting("AUTHENTICATION_RATE_LIMIT", "10/minute")', settings)
        self.assertIn("rate = settings.AUTHENTICATION_RATE_LIMIT", rate_limit)


if __name__ == "__main__":
    unittest.main()
