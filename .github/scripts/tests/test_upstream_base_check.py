# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest


SCRIPTS_DIRECTORY = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
TESTS_WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "release-metadata-tests.yml"
GENERATED_IDENTITY = REPOSITORY_ROOT / "apps" / "web" / "ce" / "components" / "license" / "release-notes.generated.ts"
sys.path.insert(0, str(SCRIPTS_DIRECTORY))

from release_metadata import MetadataError, load_upstream_base, parse_upstream_base  # noqa: E402
from upstream_base_check import check_package_revision, tag_commit  # noqa: E402


# The commit each upstream release tag names, from
# `git ls-remote https://github.com/makeplane/plane 'refs/tags/v*'`.
# Moving package_version to a release not listed here fails until it is added,
# checked the same way; CI also checks the current baseline against upstream.
UPSTREAM_TAG_COMMITS = {
    "1.4.0": "917b23a6c16d93fc00cef67900eff2755e8b13f7",
    "1.4.3": "37a15d99231042b3ff5a4401fed479fdbec9effe",
    "1.5.0": "18caf808a3af3fcabeeba7d1e8473f1367bff2d4",
    "1.5.1": "cefbcbce836f3b7519d09dd147baa125647d9a86",
    "1.5.2": "15b99aa010c9b4657be8e3472deeb8f40dbc592c",
    "1.5.3": "940e27cb8a31c153d9a96cc17934235c0149c9c8",
}

V152 = UPSTREAM_TAG_COMMITS["1.5.2"]
V140 = UPSTREAM_TAG_COMMITS["1.4.0"]


def baseline(**overrides):
    raw = {
        "repository": "https://github.com/makeplane/plane",
        "revision": V140,
        "package_version": "1.5.2",
        "package_revision": V152,
        "synced_at": "2026-12-21",
    }
    raw.update(overrides)
    return parse_upstream_base({key: value for key, value in raw.items() if value is not None})


class RepositoryBaselineTests(unittest.TestCase):
    def test_package_revision_is_the_commit_of_the_package_version_tag(self):
        upstream = load_upstream_base(REPOSITORY_ROOT / "UPSTREAM_BASE.json")
        self.assertIn(
            upstream.package_version,
            UPSTREAM_TAG_COMMITS,
            "add the release's tag commit to UPSTREAM_TAG_COMMITS",
        )
        self.assertEqual(upstream.package_revision, UPSTREAM_TAG_COMMITS[upstream.package_version])

    def test_the_build_identity_shows_the_package_revision(self):
        upstream = json.loads((REPOSITORY_ROOT / "UPSTREAM_BASE.json").read_text(encoding="utf-8"))
        generated = GENERATED_IDENTITY.read_text(encoding="utf-8")
        self.assertIn(f'revision: "{upstream["package_revision"][:8]}"', generated)
        self.assertIn(f'version: "{upstream["package_version"]}"', generated)

    def test_ci_checks_the_baseline_against_upstream(self):
        self.assertIn("python3 .github/scripts/upstream_base_check.py", TESTS_WORKFLOW_PATH.read_text(encoding="utf-8"))


class PackageRevisionTests(unittest.TestCase):
    def test_accepts_the_commit_of_the_tag(self):
        check_package_revision(baseline(), f"{V152}\trefs/tags/v1.5.2\n")

    def test_rejects_the_commit_of_an_older_release(self):
        with self.assertRaisesRegex(MetadataError, "upstream tag v1.5.2 is 15b99aa0"):
            check_package_revision(baseline(package_revision=V140), f"{V152}\trefs/tags/v1.5.2\n")

    def test_rejects_a_baseline_without_package_revision(self):
        with self.assertRaisesRegex(MetadataError, "no package_revision"):
            check_package_revision(baseline(package_revision=None), f"{V152}\trefs/tags/v1.5.2\n")

    def test_rejects_a_missing_tag(self):
        with self.assertRaisesRegex(MetadataError, "no tag v1.5.2"):
            check_package_revision(baseline(), f"{V152}\trefs/tags/v1.5.2-rc3\n")

    def test_an_annotated_tag_is_read_through_to_its_commit(self):
        output = f"{'a' * 40}\trefs/tags/v1.5.2\n{V152}\trefs/tags/v1.5.2^{{}}\n"
        self.assertEqual(tag_commit(output, "v1.5.2"), V152)

    def test_package_revision_must_be_a_full_sha(self):
        with self.assertRaisesRegex(MetadataError, "package revision"):
            baseline(package_revision="15b99aa0")

    def test_older_baselines_without_package_revision_still_parse(self):
        self.assertEqual(baseline(package_revision=None).package_revision, "")


if __name__ == "__main__":
    unittest.main()
