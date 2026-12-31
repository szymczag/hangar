# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""push-image.sh repeats the push of one digest, and never hides a failure."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "push-image.sh"
DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
VERSION_TAG = "registry.invalid/live:v1"
SHA_TAG = "registry.invalid/live:sha-1"
TAGS = (VERSION_TAG, SHA_TAG)
PUSH = [
    "create",
    f"--tag={VERSION_TAG}",
    f"--tag={SHA_TAG}",
    f"oci-layout:///layout@{DIGEST}",
]

# A registry in a JSON file: `tags`, the calls made, and the faults to show.
DOCKER = f"""#!{sys.executable}
import json, sys
from pathlib import Path

path = Path(__file__).with_name("registry.json")
registry = json.loads(path.read_text())
arguments = sys.argv[3:]
registry["calls"].append(arguments)
error = None
if arguments[0] == "create":
    tags = [a.removeprefix("--tag=") for a in arguments if a.startswith("--tag=")]
    if registry["failed_pushes"]:
        registry["failed_pushes"] -= 1
        error = "ERROR: unknown: blob unknown to registry"
        # The first tag is published before the fault.
        tags = tags[:1]
    for tag in tags:
        registry["tags"][tag] = registry["wrong"].get(tag, arguments[-1].split("@")[1])
else:
    tag = arguments[1]
    if registry["failed_inspects"].get(tag):
        registry["failed_inspects"][tag] -= 1
        error = "ERROR: failed to do request: connection refused"
    elif tag in registry["tags"]:
        print(registry["tags"][tag])
    else:
        error = f"ERROR: {{tag}}: not found"
path.write_text(json.dumps(registry))
sys.exit(error)
"""
WAITS = ["15", "30", "60", "120"]
SLEEP = """#!/bin/sh
echo "$1" >> "$(dirname "$0")/sleeps"
"""


class PushImageTests(unittest.TestCase):
    def push(self, release="true", digest=DIGEST, **registry):
        state = {"tags": {}, "wrong": {}, "failed_pushes": 0, "failed_inspects": {}, "calls": []}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (("docker", DOCKER), ("sleep", SLEEP)):
                (root / name).write_text(body, encoding="utf-8")
                (root / name).chmod(0o755)
            (root / "registry.json").write_text(json.dumps(state | registry), encoding="utf-8")
            (root / "sleeps").touch()
            result = subprocess.run(
                [str(SCRIPT), "/layout", digest, *TAGS],
                env={"PATH": f"{root}:{os.environ['PATH']}", "IS_RELEASE": release},
                capture_output=True,
                text=True,
                check=False,
            )
            after = json.loads((root / "registry.json").read_text(encoding="utf-8"))
            self.pushes = [call for call in after["calls"] if call[0] == "create"]
            self.tags = after["tags"]
            self.sleeps = (root / "sleeps").read_text(encoding="utf-8").split()
        self.errors = result.stderr
        return result.returncode

    def assert_published(self, attempts):
        self.assertEqual(self.tags, {VERSION_TAG: DIGEST, SHA_TAG: DIGEST})
        self.assertEqual(self.pushes, [PUSH] * attempts)
        self.assertEqual(self.sleeps, WAITS[: attempts - 1])

    def test_a_good_push_happens_once(self):
        for release in ("true", "false"):
            with self.subTest(release=release):
                self.assertEqual(self.push(release), 0)
                self.assert_published(attempts=1)

    def test_a_failed_push_waits_and_is_repeated_with_the_same_digest(self):
        # Also for a release, whose first tag the failed attempt has published.
        for release in ("true", "false"):
            with self.subTest(release=release):
                self.assertEqual(self.push(release, failed_pushes=4), 0)
                self.assert_published(attempts=5)

    def test_the_fifth_failure_is_final(self):
        self.assertEqual(self.push(failed_pushes=5), 1)
        self.assertEqual(self.pushes, [PUSH] * 5)
        self.assertEqual(self.sleeps, WAITS)

    def test_both_tags_are_checked_after_the_push(self):
        for tag in TAGS:
            with self.subTest(tag=tag):
                self.assertEqual(self.push("false", wrong={tag: OTHER}), 1)

    def test_a_push_that_cannot_be_checked_is_a_failure(self):
        for tag in TAGS:
            with self.subTest(tag=tag):
                self.assertEqual(self.push("false", failed_inspects={tag: 5}), 1)

    def test_a_release_tag_never_moves(self):
        for tag in TAGS:
            with self.subTest(tag=tag):
                self.assertEqual(self.push(tags={tag: OTHER}), 1)
                self.assertEqual(self.tags, {tag: OTHER})
                self.assertEqual((self.pushes, self.sleeps), ([], []))
                self.assertIn(f"{tag} already points to {OTHER}", self.errors)

    def test_a_release_tag_with_the_same_digest_is_fine(self):
        self.assertEqual(self.push(tags={VERSION_TAG: DIGEST, SHA_TAG: DIGEST}), 0)
        self.assert_published(attempts=1)

    def test_a_preview_tag_moves(self):
        self.assertEqual(self.push("false", tags={VERSION_TAG: OTHER, SHA_TAG: OTHER}), 0)
        self.assert_published(attempts=1)

    def test_a_release_stops_when_it_cannot_tell_whether_a_tag_exists(self):
        for tag in TAGS:
            with self.subTest(tag=tag):
                self.assertEqual(self.push(failed_inspects={tag: 5}), 1)
                self.assertEqual((self.pushes, self.tags), ([], {}))
                self.assertIn(f"Could not tell whether {tag} exists", self.errors)

    def test_a_short_fault_of_that_question_is_asked_again(self):
        self.assertEqual(self.push(failed_inspects={VERSION_TAG: 1}), 0)
        self.assertEqual((self.pushes, self.sleeps), ([PUSH], ["15"]))

    def test_nothing_is_pushed_without_a_digest_or_the_kind_of_build(self):
        for arguments in ({"digest": ""}, {"release": ""}):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.push(**arguments), 2)
                self.assertEqual(self.pushes, [])


if __name__ == "__main__":
    unittest.main()
