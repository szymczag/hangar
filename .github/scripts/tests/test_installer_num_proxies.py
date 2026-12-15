# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""`setup.sh` asks for the proxy topology on a new install, and only then.

NUM_PROXIES decides which X-Forwarded-For entry the API takes as the client
address, so every per-address rate limit depends on it. The template ships it
empty because only the operator knows what sits in front of the bundled proxy.
A new install asks how many HTTP proxies are in front and writes that number
plus one, for the bundled proxy. An upgrade, a repeated install and an
unattended install never ask, and an existing value is never changed.

These tests run the real `download` from install.sh, with the deployment files
taken from deployments/cli/community through HANGAR_INSTALL_SOURCE_DIR, and
replace only what reaches Docker or generates secrets.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
COMMUNITY = REPOSITORY_ROOT / "deployments" / "cli" / "community"
INSTALL = COMMUNITY / "install.sh"
README = COMMUNITY / "README.md"

FUNCTIONS = (
    "copyEnvFile",
    "moveEnvFile",
    "getEnvValue",
    "updateEnvFile",
    "updateCustomVariables",
    "syncEnvFile",
    "copyLocalAssets",
    "stageDeploymentFiles",
    "askNumProxies",
    "download",
)
STUBS = (
    "function checkSecretKeyRotation() { :; }\n"
    "function generateStorageCredentials() { :; }\n"
    "function generateSecrets() { :; }\n"
    "function finishDownload() { :; }\n"
)
QUESTION = "How many HTTP reverse proxies, load balancers or CDNs sit in front of Hangar?"


def _function(source: str, name: str) -> str:
    match = re.search(rf"^function {name}\(\)\s*\{{.*?^}}$", source, re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError(f"install.sh has no {name}()")
    return match.group(0)


def _program() -> str:
    source = INSTALL.read_text()
    return "\n".join(_function(source, name) for name in FUNCTIONS) + "\n" + STUBS + 'download "false"\n'


def _setting(env: str, name: str) -> str:
    values = [line.split("=", 1)[1] for line in env.splitlines() if line.startswith(f"{name}=")]
    if len(values) != 1:
        raise AssertionError(f"plane.env has {len(values)} {name} lines")
    return values[0]


class Run:
    def __init__(self, result: subprocess.CompletedProcess, env: str):
        self.stdout = result.stdout
        self.stderr = result.stderr
        self.env = env
        self.num_proxies = _setting(env, "NUM_PROXIES")


def _download(answers, assume_yes: bool = False, existing_env=None) -> Run:
    """Runs download in a scratch install directory.

    answers: what is typed on stdin, or None for no stdin at all.
    existing_env: the lines of a plane.env already there (an upgrade), or None.
    """
    with tempfile.TemporaryDirectory() as scratch:
        install_dir = Path(scratch) / "plane-app"
        (install_dir / "archive").mkdir(parents=True)
        env_path = install_dir / "plane.env"
        if existing_env is not None:
            env_path.write_text("\n".join(existing_env) + "\n")
        environment = {
            "SCRIPT_DIR": scratch,
            "PLANE_INSTALL_DIR": str(install_dir),
            "DOCKER_ENV_PATH": str(env_path),
            "MIGRATE_STORAGE_SCRIPT": str(install_dir / "migrate-object-storage.sh"),
            "HANGAR_INSTALL_SOURCE_DIR": str(COMMUNITY),
            "HANGAR_ASSUME_YES": "1" if assume_yes else "0",
            "DOCKERHUB_USER": "ghcr.io/szymczag",
            "APP_RELEASE": "v9.9.9",
            "PULL_POLICY": "if_not_present",
            "CUSTOM_BUILD": "false",
            "OS_NAME": "Linux",
            "PATH": "/usr/bin:/bin",
        }
        result = subprocess.run(
            ["bash", "-c", _program()],
            capture_output=True,
            text=True,
            input=answers,
            stdin=subprocess.DEVNULL if answers is None else None,
            env=environment,
            check=True,
            timeout=60,
        )
        return Run(result, env_path.read_text())


# What an earlier release's plane.env carries.
UPGRADE_ENV = [
    "APP_RELEASE=v9.9.8",
    "SECRET_KEY=kept",
    "NUM_PROXIES=4",
]


class NewInstallTests(unittest.TestCase):
    def test_the_answer_counts_the_proxies_in_front_plus_the_bundled_one(self):
        for answer, expected in (("0", "1"), ("1", "2"), ("9", "10")):
            with self.subTest(answer=answer):
                run = _download(f"{answer}\n")
                self.assertIn(QUESTION, run.stdout)
                self.assertEqual(run.num_proxies, expected)

    def test_enter_takes_the_default_of_no_proxy_in_front(self):
        run = _download("\n")
        self.assertIn(QUESTION, run.stdout)
        self.assertEqual(run.num_proxies, "1")

    def test_invalid_answers_are_asked_again(self):
        run = _download("two\n-1\n10\n1.5\n3\n")
        for answer in ("two", "-1", "10", "1.5"):
            self.assertIn(f"{answer}: enter a whole number from 0 to 9.", run.stdout)
        self.assertEqual(run.num_proxies, "4")

    def test_an_unattended_install_does_not_ask_and_leaves_it_empty(self):
        run = _download("2\n", assume_yes=True)
        self.assertNotIn(QUESTION, run.stdout)
        self.assertEqual(run.num_proxies, "")
        self.assertIn("NOTICE: NUM_PROXIES is empty in plane.env", run.stderr)

    def test_no_answer_on_stdin_leaves_it_empty(self):
        for answers in (None, "", "seven\n"):
            with self.subTest(answers=answers):
                run = _download(answers)
                self.assertEqual(run.num_proxies, "")
                self.assertIn("NOTICE: NUM_PROXIES is empty in plane.env", run.stderr)


    def test_shell_syntax_in_an_answer_is_never_evaluated(self):
        # The answer reaches $((...)) after validation, and bash evaluates an
        # array subscript there, so a check after the arithmetic would be too late.
        with tempfile.TemporaryDirectory() as scratch:
            marker = Path(scratch) / "evaluated"
            answers = (
                f"$(touch {marker})",
                f"`touch {marker}`",
                f"1;touch {marker}",
                f"1 && touch {marker}",
                f"a[$(touch {marker})]",
                f"x[$(touch {marker})]+1",
                "$((1+1))",
            )
            unanswered = _download(None)
            for answer in answers:
                with self.subTest(answer=answer):
                    run = _download(f"{answer}\n")
                    self.assertIn(f"{answer}: enter a whole number from 0 to 9.", run.stdout)
                    self.assertFalse(marker.exists(), f"{answer} was evaluated")
                    self.assertEqual(run.env, unanswered.env)

    def test_the_confirmation_names_the_check_on_the_recorded_address(self):
        # The bundled Caddy keeps no access log, and its client_ip is the
        # leftmost X-Forwarded-For entry, which the client writes: the address
        # the API records is the one to check.
        for answer in ("0", "2"):
            with self.subTest(answer=answer):
                run = _download(f"{answer}\n")
                self.assertIn("sign in from outside your network, then run ", run.stderr)
                self.assertIn(" logs api'. The remote_addr of your requests must be your own public address", run.stderr)
                self.assertNotIn("remote_ip", run.stderr)
                self.assertNotIn("client_ip", run.stderr)
                self.assertNotIn("access log", run.stderr)

    def test_no_proxy_in_front_needs_no_trusted_proxies_notice(self):
        run = _download("0\n")
        self.assertNotIn("TRUSTED_PROXIES", run.stderr)

    def test_proxies_in_front_name_trusted_proxies_and_reachability(self):
        run = _download("2\n")
        self.assertIn("NOTICE: TRUSTED_PROXIES in plane.env is 0.0.0.0/0", run.stderr)
        self.assertIn("address ranges of those 2 proxies only", run.stderr)
        self.assertIn("reachable only through those proxies", run.stderr)
        # It cannot know the ranges, so it leaves the template's value alone.
        self.assertEqual(_setting(run.env, "TRUSTED_PROXIES"), "0.0.0.0/0")


class UpgradeTests(unittest.TestCase):
    def test_an_upgrade_does_not_ask_and_keeps_the_value(self):
        for assume_yes in (False, True):
            with self.subTest(assume_yes=assume_yes):
                run = _download("1\n", assume_yes=assume_yes, existing_env=UPGRADE_ENV)
                self.assertNotIn(QUESTION, run.stdout)
                self.assertEqual(run.num_proxies, "4")

    def test_an_upgrade_from_an_empty_value_does_not_ask_either(self):
        empty = [line for line in UPGRADE_ENV if not line.startswith("NUM_PROXIES=")] + ["NUM_PROXIES="]
        run = _download("1\n", existing_env=empty)
        self.assertNotIn(QUESTION, run.stdout)
        self.assertEqual(run.num_proxies, "")


class DocumentationTests(unittest.TestCase):
    def test_the_all_in_one_guide_names_the_file_the_api_request_log_reaches(self):
        aio = REPOSITORY_ROOT / "deployments" / "aio" / "community"
        program = re.search(r"^\[program:api\]\n(.*?)(?=^\[|\Z)", (aio / "supervisor.conf").read_text(), re.S | re.M)
        self.assertIsNotNone(program)
        stderr_log = re.search(r"^stderr_logfile=(\S+)$", program.group(1), re.M).group(1)
        # The request logger writes through a StreamHandler with no stream set,
        # which is standard error, and supervisord keeps that in stderr_logfile.
        production = (REPOSITORY_ROOT / "apps" / "api" / "plane" / "settings" / "production.py").read_text()
        console = re.search(r'"console": \{(.*?)\}', production, re.S).group(1)
        self.assertIn('"class": "logging.StreamHandler"', console)
        self.assertNotIn("stream", console)
        self.assertRegex(production, r'"plane\.api\.request": \{\s*"level": [^\n]+\n\s*"handlers": \["console"\]')

        guide = (aio / "README.md").read_text()
        self.assertIn(f"docker exec <container-name> tail -F {stderr_log} | grep --line-buffered '\"plane.api.request\"'", guide)
        self.assertIn("The `remote_addr` of your requests must be your", guide)
        self.assertNotIn("access log", guide.split("## Troubleshooting")[0])
        self.assertNotIn("`remote_ip`", guide)


    def test_the_install_guide_describes_the_question(self):
        guide = README.read_text()
        self.assertIn("How many HTTP reverse proxies, load balancers or CDNs sit in front of Hangar?", guide)
        self.assertIn("never asks on an upgrade", guide)
        self.assertIn("must list the address ranges of those proxies only", guide)
        self.assertIn("The bundled proxy must be reachable only through those proxies", guide)
        self.assertIn("then run `./setup.sh logs api`", guide)
        self.assertIn("its `remote_addr` must be your own public address", guide)
        # Neither can be checked on the bundled proxy: it keeps no access log,
        # and its client_ip is whatever the client wrote leftmost.
        self.assertNotIn("access log", guide)
        self.assertNotIn("`client_ip`", guide)


if __name__ == "__main__":
    unittest.main()
