# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The visual suite runs in parts; together they must be the whole suite."""

import os
from pathlib import Path
import re
import subprocess
import textwrap
import unittest


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "visual-regression.yml"
SCRIPT = REPOSITORY_ROOT / "scripts" / "vr.mjs"


class VisualRegressionSplitTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_the_parts_are_numbered_from_one_without_a_gap(self):
        shards = re.findall(r"^ +shard: \[([^\]]*)\]$", self.workflow, re.MULTILINE)

        self.assertEqual(len(shards), 1)
        parts = [int(part) for part in shards[0].split(",")]
        self.assertEqual(parts, list(range(1, len(parts) + 1)))
        self.assertNotRegex(self.workflow, r"(?m)^ +(include|exclude):")

    def test_every_run_takes_its_part_of_as_many_as_there_are_jobs(self):
        runs = [
            line
            for line in self.workflow.splitlines()
            if re.search(r"run: .*(pnpm vr|vr\.mjs)", line)
        ]

        self.assertEqual(len(runs), 2)
        for line in runs:
            self.assertIn('"--shard=$SHARD"', line)
        self.assertEqual(
            self.workflow.count("SHARD: ${{ matrix.shard }}/${{ strategy.job-total }}"), 2
        )

    def test_a_failed_part_keeps_the_other_and_its_own_artifact(self):
        self.assertIn("fail-fast: false", self.workflow)
        self.assertIn("name: visual-regression-failures-${{ matrix.shard }}", self.workflow)

    def test_the_first_part_runs_the_security_suite(self):
        script = SCRIPT.read_text(encoding="utf-8")

        self.assertIn('const runsSecuritySuite = !shard || shard[1] === "1";', script)
        self.assertRegex(
            script, r'if \(runsSecuritySuite\) \{\s+run\([^;]*"security/playwright\.config\.ts"'
        )

    def test_the_required_check_needs_every_part(self):
        gate = self.workflow.split("\n  visual-regression:\n", 1)[1]
        self.assertIn("name: Visual regression\n", gate)
        self.assertIn("needs: [changes, visual]", gate)
        self.assertIn("if: always()", gate)
        script = textwrap.dedent(gate.split("run: |\n", 1)[1])

        cases = {
            ("success", "true", "success"): True,
            ("success", "false", "skipped"): True,
            ("success", "true", "failure"): False,
            ("success", "true", "cancelled"): False,
            ("success", "true", "skipped"): False,
            ("success", "", "skipped"): False,
            ("failure", "", "skipped"): False,
            ("cancelled", "", "skipped"): False,
        }
        for (changes, web, visual), passes in cases.items():
            with self.subTest(changes=changes, web=web, visual=visual):
                result = subprocess.run(
                    ["bash", "-c", script],
                    env={
                        "PATH": os.environ["PATH"],
                        "CHANGES_RESULT": changes,
                        "WEB_CHANGED": web,
                        "VISUAL_RESULT": visual,
                    },
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, passes)


if __name__ == "__main__":
    unittest.main()
