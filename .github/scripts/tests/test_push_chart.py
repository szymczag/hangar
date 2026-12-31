# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""push-chart.sh repeats the push of one package, and never replaces a chart."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "push-chart.sh"
CHART = "registry.invalid/charts/hangar:1.2.3"
PACKAGE = b"the package"
WAITS = ["15", "30", "60", "120"]


def manifest(package: bytes) -> str:
    return json.dumps({"layers": [{"digest": "sha256:" + hashlib.sha256(package).hexdigest()}]})


def digest(document: str) -> str:
    return "sha256:" + hashlib.sha256(document.encode()).hexdigest()


# `docker buildx imagetools inspect` and `helm push` on a registry in a JSON
# file: the published `manifest`, the pushes made, and the faults to show.
TOOL = f"""#!{sys.executable}
import hashlib, json, sys
from pathlib import Path

path = Path(__file__).with_name("registry.json")
registry = json.loads(path.read_text())
error = None
if Path(__file__).name == "helm":
    registry["pushes"].append(sys.argv[1:])
    fault = registry["faults"].pop(0) if registry["faults"] else None
    if fault != "refused":
        registry["manifest"] = registry["result"]
    if fault in ("refused", "published"):
        error = "Error: blob unknown to registry"
    elif fault != "silent":
        print("Pushed: " + sys.argv[3])
        print("Digest: sha256:" + hashlib.sha256(registry["result"].encode()).hexdigest())
elif registry["failed_inspects"]:
    registry["failed_inspects"] -= 1
    error = "ERROR: failed to do request: connection refused"
elif registry["manifest"] is None:
    error = "ERROR: {CHART}: not found"
elif "--raw" in sys.argv:
    print(registry["manifest"], end="")
else:
    published = registry["resolves_to"] or registry["manifest"]
    print("sha256:" + hashlib.sha256(published.encode()).hexdigest())
path.write_text(json.dumps(registry))
sys.exit(error)
"""
SLEEP = """#!/bin/sh
echo "$1" >> "$(dirname "$0")/sleeps"
"""


class PushChartTests(unittest.TestCase):
    def push(self, **registry):
        state = {
            "manifest": None,
            "result": manifest(PACKAGE),
            "resolves_to": None,
            "faults": [],
            "failed_inspects": 0,
            "pushes": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (("docker", TOOL), ("helm", TOOL), ("sleep", SLEEP)):
                (root / name).write_text(body, encoding="utf-8")
                (root / name).chmod(0o755)
            (root / "registry.json").write_text(json.dumps(state | registry), encoding="utf-8")
            (root / "sleeps").touch()
            package = root / "hangar-1.2.3.tgz"
            package.write_bytes(PACKAGE)
            result = subprocess.run(
                [str(SCRIPT), str(package), CHART],
                env={"PATH": f"{root}:{os.environ['PATH']}"},
                capture_output=True,
                text=True,
                check=False,
            )
            after = json.loads((root / "registry.json").read_text(encoding="utf-8"))
            self.sleeps = (root / "sleeps").read_text(encoding="utf-8").split()
            for push in after["pushes"]:
                self.assertEqual(push, ["push", str(package), "oci://registry.invalid/charts"])
        self.pushes = len(after["pushes"])
        self.manifest = after["manifest"]
        self.output, self.errors = result.stdout, result.stderr
        return result.returncode

    def assert_published(self, pushes):
        self.assertEqual(self.output, digest(manifest(PACKAGE)) + "\n")
        self.assertEqual((self.pushes, self.sleeps), (pushes, WAITS[: pushes - 1]))

    def test_a_good_push_happens_once_and_only_prints_the_digest(self):
        self.assertEqual(self.push(), 0)
        self.assert_published(pushes=1)

    def test_a_refused_push_waits_and_is_repeated(self):
        self.assertEqual(self.push(faults=["refused"] * 4), 0)
        self.assert_published(pushes=5)

    def test_the_fifth_failure_is_final(self):
        self.assertEqual(self.push(faults=["refused"] * 5), 1)
        self.assertEqual((self.output, self.pushes, self.sleeps), ("", 5, WAITS))

    def test_a_failed_push_that_did_publish_the_chart_is_repeated(self):
        for fault in ("published", "silent"):
            with self.subTest(fault=fault):
                self.assertEqual(self.push(faults=[fault]), 0)
                self.assert_published(pushes=2)

    def test_a_published_version_is_never_replaced(self):
        # Not even by the same package: this run has not pushed it.
        for package in (b"another package", PACKAGE):
            with self.subTest(package=package):
                self.assertEqual(self.push(manifest=manifest(package)), 1)
                self.assertEqual(self.manifest, manifest(package))
                self.assertEqual((self.output, self.pushes, self.sleeps), ("", 0, []))
                self.assertIn(f"{CHART} is already published", self.errors)

    def test_a_chart_of_someone_else_between_two_attempts_is_not_replaced(self):
        # The failed push leaves a chart that is not this package.
        self.assertEqual(self.push(faults=["published"], result=manifest(b"another package")), 1)
        self.assertEqual((self.output, self.pushes), ("", 1))
        self.assertIn(f"{CHART} is already published", self.errors)

    def test_an_unanswered_question_stops_the_release(self):
        self.assertEqual(self.push(failed_inspects=5), 1)
        self.assertEqual((self.output, self.pushes, self.manifest), ("", 0, None))
        self.assertIn(f"Could not tell whether {CHART} exists", self.errors)

    def test_a_short_fault_of_that_question_is_asked_again(self):
        self.assertEqual(self.push(failed_inspects=1), 0)
        self.assertEqual((self.pushes, self.sleeps), (1, ["15"]))

    def test_the_version_must_point_to_what_was_pushed(self):
        self.assertEqual(self.push(resolves_to=manifest(b"another package")), 1)
        self.assertEqual(self.output, "")


if __name__ == "__main__":
    unittest.main()
