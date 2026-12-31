# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A pull request that changes the API is noticed however many files it has."""

import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
# Longer than a pipe holds.
DOCS = "".join(f"docs/a/long/directory/name/for/the/list/{i:05d}.md\n" for i in range(3000))


def detect(workflow: str, files: str) -> str:
    """Run the step's own script on a pull request that changes `files`."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    step = text.split("id: filter\n", 1)[1].split("run: |\n", 1)[1]
    # The script ends at the first line that is indented less.
    lines = []
    for line in step.splitlines():
        if line and not line.startswith(" " * 10):
            break
        lines.append(line)
    script = textwrap.dedent("\n".join(lines))

    with tempfile.TemporaryDirectory() as directory:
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
        return output.read_text(encoding="utf-8")


class ApiChangeDetectionTests(unittest.TestCase):
    def test_long_lists_of_changed_files(self):
        for workflow in ("api-tests.yml", "pull-request-build-lint-api.yml"):
            with self.subTest(workflow=workflow):
                self.assertEqual(detect(workflow, "apps/api/manage.py\n" + DOCS), "api=true\n")
                self.assertEqual(detect(workflow, DOCS), "api=false\n")


if __name__ == "__main__":
    unittest.main()
