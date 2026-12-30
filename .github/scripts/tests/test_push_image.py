# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""push-image.sh repeats the push of one digest, and never hides a failure."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "push-image.sh"
DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
TAGS = ("registry.invalid/live:v1", "registry.invalid/live:sha-1")
PUSH = (
    f"buildx imagetools create --tag={TAGS[0]} --tag={TAGS[1]} oci-layout:///layout@{DIGEST}"
)

# Fails the first $FAILURES pushes; says that every tag has $PUBLISHED.
DOCKER = """#!/bin/sh
echo "$*" >> "$LOG"
case "$3" in
  create) [ "$(grep -c ' create ' "$LOG")" -gt "$FAILURES" ] ;;
  inspect) echo "$PUBLISHED" ;;
esac
"""


class PushImageTests(unittest.TestCase):
    def push(self, failures=0, published=DIGEST, digest=DIGEST):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (("docker", DOCKER), ("sleep", "#!/bin/sh\n")):
                (root / name).write_text(body, encoding="utf-8")
                (root / name).chmod(0o755)
            log = root / "log"
            log.touch()
            result = subprocess.run(
                [str(SCRIPT), "/layout", digest, *TAGS],
                env={
                    "PATH": f"{root}:{os.environ['PATH']}",
                    "LOG": str(log),
                    "FAILURES": str(failures),
                    "PUBLISHED": published,
                },
                capture_output=True,
                check=False,
            )
            calls = log.read_text(encoding="utf-8").splitlines()
        return result.returncode, [call for call in calls if " create " in call]

    def test_a_good_push_happens_once(self):
        self.assertEqual(self.push(), (0, [PUSH]))

    def test_a_failed_push_is_repeated_with_the_same_digest(self):
        self.assertEqual(self.push(failures=2), (0, [PUSH] * 3))

    def test_the_third_failure_is_final(self):
        self.assertEqual(self.push(failures=3), (1, [PUSH] * 3))

    def test_a_tag_with_another_digest_is_a_failure(self):
        self.assertEqual(self.push(published=OTHER), (1, [PUSH] * 3))

    def test_nothing_is_pushed_without_a_digest(self):
        self.assertEqual(self.push(digest=""), (2, []))


if __name__ == "__main__":
    unittest.main()
