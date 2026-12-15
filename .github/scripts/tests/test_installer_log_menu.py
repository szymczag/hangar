# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The installers' log menu never evaluates what is typed at it.

`viewLogs` in install.sh (Compose) and swarm.sh (Swarm) asks for a service
number. Bash evaluates an array subscript in an arithmetic context, so checking
the answer with `(( ... ))` alone ran any command written inside `a[...]`. The
answer must be digits before it reaches arithmetic.

These tests run the real `viewLogs` with the log viewer itself replaced.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = (
    REPOSITORY_ROOT / "deployments" / "cli" / "community" / "install.sh",
    REPOSITORY_ROOT / "deployments" / "swarm" / "community" / "swarm.sh",
)
STUBS = (
    'function viewSpecificLogs() { echo "VIEW $1"; }\n'
    "function askForAction() { echo MENU; }\n"
)
INVALID = "Invalid selection. Please enter a number between 0 and 11."


def _view_logs(script: Path, answers: str) -> subprocess.CompletedProcess:
    match = re.search(r"^function viewLogs\(\)\s*\{.*?^}$", script.read_text(), re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError(f"{script.name} has no viewLogs()")
    return subprocess.run(
        ["bash", "-c", match.group(0) + "\n" + STUBS + "viewLogs logs\n"],
        capture_output=True,
        text=True,
        input=answers,
        env={"PATH": "/usr/bin:/bin"},
        timeout=30,
    )


class LogMenuTests(unittest.TestCase):
    def test_shell_syntax_in_the_answer_is_never_evaluated(self):
        with tempfile.TemporaryDirectory() as scratch:
            payloads = (
                "a[$(touch {marker})]",
                "x[$(touch {marker})]+1",
                "$(touch {marker})",
                "1;touch {marker}",
                "12",
                "-1",
            )
            for script in SCRIPTS:
                for index, template in enumerate(payloads):
                    marker = Path(scratch) / f"{script.stem}-{index}"
                    payload = template.format(marker=marker)
                    with self.subTest(script=script.name, payload=payload):
                        result = _view_logs(script, f"{payload}\n3\n")
                        self.assertFalse(marker.exists(), f"{payload} was evaluated")
                        self.assertIn(INVALID, result.stdout)
                        self.assertIn("VIEW ", result.stdout)

    def test_a_valid_number_still_selects_a_service(self):
        for script in SCRIPTS:
            with self.subTest(script=script.name):
                result = _view_logs(script, "3\n")
                self.assertNotIn(INVALID, result.stdout)
                self.assertIn("VIEW ", result.stdout)

    def test_no_answer_ends_without_asking_forever(self):
        for script in SCRIPTS:
            for answers in ("", "a[1]\n"):
                with self.subTest(script=script.name, answers=answers):
                    result = _view_logs(script, answers)
                    self.assertIn("INVALID SERVICE NAME SUPPLIED", result.stdout)


if __name__ == "__main__":
    unittest.main()
