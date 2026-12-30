# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The visual suite runs in parts; together they must be the whole suite."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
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

    def test_only_a_soak_gets_more_time(self):
        visual = self.workflow.split("\n  visual:\n", 1)[1].split("\n  visual-regression:\n", 1)[0]

        self.assertEqual(
            re.findall(r"timeout-minutes: (.*)", visual),
            [
                "${{ (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')"
                " && 75 || 30 }}"
            ],
        )

    def test_a_failure_is_never_ignored(self):
        self.assertNotIn("continue-on-error", self.workflow)

    def test_a_long_list_of_changed_files_still_counts_as_visual(self):
        step = self.workflow.split("id: filter\n", 1)[1].split("run: |\n", 1)[1]
        script = textwrap.dedent(step.split("\n  visual:\n", 1)[0])
        # Longer than a pipe holds, with the match on the first line.
        docs = "".join(f"docs/a/long/directory/name/for/the/list/{i:05d}.md\n" for i in range(3000))

        for files, expected in (("apps/web/a.tsx\n" + docs, "true"), (docs, "false")):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "files").write_text(files, encoding="utf-8")
                gh = root / "gh"
                gh.write_text(f"#!/bin/sh\nexec cat '{root}/files'\n", encoding="utf-8")
                gh.chmod(0o755)
                output = root / "output"
                subprocess.run(
                    ["bash", "-c", script],
                    env={
                        "PATH": f"{root}:{os.environ['PATH']}",
                        "PR": "1",
                        "REPOSITORY": "owner/name",
                        "GITHUB_OUTPUT": str(output),
                    },
                    check=True,
                )
                self.assertEqual(output.read_text(encoding="utf-8"), f"web={expected}\n")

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
