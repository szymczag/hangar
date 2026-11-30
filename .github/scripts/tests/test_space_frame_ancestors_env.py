# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Compose and Swarm operators must be able to set HANGAR_SPACE_FRAME_ANCESTORS.

The space server reads it to decide who may embed a published board. The
published `docker-compose.yml` has no `env_file`, so a value set in `plane.env`
reaches a container only through that service's `environment` list. Up to
0.8.0-rc.1 the space service had none, and the variable could be set on Helm and
the all-in-one image but silently did nothing on Compose or on Swarm, which
deploys the same file with `plane.env` sourced into its shell.

These tests pin the passthrough (space only, empty by default, which space
treats as 'self'), the template entry, and that `setup.sh upgrade` and
`swarm.sh` keep the documented double-quoted value intact.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMMUNITY = REPOSITORY_ROOT / "deployments" / "cli" / "community"
COMPOSE_PATH = COMMUNITY / "docker-compose.yml"
VARIABLES_PATH = COMMUNITY / "variables.env"
INSTALL = COMMUNITY / "install.sh"
SWARM = REPOSITORY_ROOT / "deployments" / "swarm" / "community" / "swarm.sh"
SPACE_ENTRY = REPOSITORY_ROOT / "apps" / "space" / "app" / "entry.server.tsx"

NAME = "HANGAR_SPACE_FRAME_ANCESTORS"
EXAMPLE = "'self' https://intranet.example.com"


def _services(text: str) -> dict:
    """Map each Compose service name to the text of its block."""
    section = text[text.index("\nservices:\n") + len("\nservices:\n") :]
    end = re.search(r"^\S", section, re.MULTILINE)
    if end:
        section = section[: end.start()]
    blocks, name, lines = {}, None, []
    for line in section.splitlines():
        match = re.match(r"^  ([a-z0-9-]+):\s*$", line)
        if match:
            if name:
                blocks[name] = "\n".join(lines)
            name, lines = match.group(1), []
        elif name:
            lines.append(line)
    if name:
        blocks[name] = "\n".join(lines)
    return blocks


def _function(source: str, name: str, script: Path) -> str:
    match = re.search(rf"^function {name}\(\)\s*\{{.*?^}}$", source, re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError(f"{script.name} has no {name}()")
    return match.group(0)


def _template_example() -> str:
    """The commented example line in variables.env, uncommented."""
    for line in VARIABLES_PATH.read_text().splitlines():
        if line.startswith(f"# {NAME}="):
            return line[2:]
    raise AssertionError(f"variables.env shows no example {NAME}= line")


class ComposePassthroughTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compose = COMPOSE_PATH.read_text()
        cls.services = _services(cls.compose)

    def test_space_reads_the_name_compose_forwards(self):
        self.assertIn(f"env.{NAME}", SPACE_ENTRY.read_text())

    def test_space_receives_it_with_an_empty_default(self):
        space = self.services["space"]
        self.assertRegex(space, r"(?m)^    environment:$")
        self.assertRegex(space, rf"(?m)^      {NAME}: \$\{{{NAME}:-\}}$")

    def test_no_other_service_receives_it(self):
        others = sorted(name for name, block in self.services.items() if name != "space" and NAME in block)
        self.assertEqual(others, [])
        # Not through a shared anchor, which would hand it to other services.
        self.assertNotRegex(self.compose, rf"(?m)^  {NAME}:")

    def test_the_rendered_service_gets_the_value_and_empty_when_unset(self):
        """Compose interpolates from plane.env; Swarm from the sourced shell."""
        line = re.search(rf"(?m)^      {NAME}: (.+)$", self.services["space"]).group(1)
        for environment, expected in (({NAME: EXAMPLE}, EXAMPLE), ({}, "")):
            with self.subTest(environment=environment):
                result = subprocess.run(
                    ["bash", "-c", f'printf "%s" "{line}"'],
                    check=True,
                    capture_output=True,
                    text=True,
                    env={"PATH": "/usr/bin:/bin", **environment},
                )
                self.assertEqual(result.stdout, expected)


class TemplateTests(unittest.TestCase):
    def test_the_template_offers_the_key_empty(self):
        """A real key, not only a comment: upgrades carry over only keys the new template has."""
        lines = VARIABLES_PATH.read_text().splitlines()
        self.assertIn(f"{NAME}=", lines)

    def test_the_template_points_at_the_policy_documentation(self):
        text = VARIABLES_PATH.read_text()
        entry = text[: text.index(f"\n{NAME}=")]
        comment = entry[entry.rindex("\n\n") :]
        self.assertIn("docs/content-security-policy.md", comment)
        for token in ("'self'", "'none'", "https://host[:port]", "*."):
            self.assertIn(token, comment)

    def test_the_documented_example_sources_as_written(self):
        """swarm.sh sources plane.env; the double quotes keep 'self' quoted."""
        result = subprocess.run(
            ["bash", "-c", f'set -o allexport; {_template_example()}; set +o allexport; printf "%s" "${NAME}"'],
            check=True,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(result.stdout, EXAMPLE)

    def test_the_whole_template_still_sources(self):
        result = subprocess.run(
            ["bash", "-c", f'set -e -o allexport; source "{VARIABLES_PATH}"; printf "[%s]" "${NAME}"'],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "[]")


class UpgradeTests(unittest.TestCase):
    """syncEnvFile copies the previous plane.env's values onto the new template."""

    FUNCTIONS = {
        INSTALL: ("getEnvValue", "updateEnvFile", "updateCustomVariables", "syncEnvFile"),
        SWARM: ("getEnvValue", "updateEnvFile", "syncEnvFile"),
    }

    def _upgrade(self, script: Path, previous: str) -> str:
        source = script.read_text()
        program = "OS_NAME=Linux\n" + "\n".join(_function(source, n, script) for n in self.FUNCTIONS[script])
        program += "\nsyncEnvFile\n"
        with tempfile.TemporaryDirectory() as scratch:
            directory = Path(scratch)
            (directory / "plane.env").write_text(VARIABLES_PATH.read_text())
            (directory / "plane.env.bak").write_text(previous)
            subprocess.run(
                ["bash", "-c", program],
                check=True,
                capture_output=True,
                text=True,
                env={
                    "PATH": "/usr/bin:/bin",
                    "PLANE_INSTALL_DIR": scratch,
                    "DOCKER_ENV_PATH": str(directory / "plane.env"),
                    "DOCKERHUB_USER": "ghcr.io/szymczag",
                    "APP_RELEASE": "stable",
                    "PULL_POLICY": "if_not_present",
                    "CUSTOM_BUILD": "false",
                },
            )
            return (directory / "plane.env").read_text()

    def test_a_value_set_before_the_upgrade_is_kept_verbatim(self):
        for script in (INSTALL, SWARM):
            with self.subTest(script=script.name):
                upgraded = self._upgrade(script, f"APP_DOMAIN=example.com\n{NAME}=\"{EXAMPLE}\"\n")
                self.assertIn(f'\n{NAME}="{EXAMPLE}"\n', upgraded)
                self.assertEqual(upgraded.count(f"\n{NAME}="), 1)

    def test_an_install_from_before_the_setting_upgrades_to_the_default(self):
        for script in (INSTALL, SWARM):
            with self.subTest(script=script.name):
                upgraded = self._upgrade(script, "APP_DOMAIN=example.com\n")
                self.assertIn(f"\n{NAME}=\n", upgraded)


if __name__ == "__main__":
    unittest.main()
