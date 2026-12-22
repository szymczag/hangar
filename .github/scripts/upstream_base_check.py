#!/usr/bin/env python3

# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Check that UPSTREAM_BASE.json names the commit of upstream's release tag.

`package_revision` must be the commit that upstream's `v<package_version>` tag
names. The build identity dialog shows it beside the package version, so a value
left over from an earlier baseline shows a revision that is not that release.
`revision` is a different field: the last upstream commit in Hangar's history,
which release metadata checks for ancestry.

Run by .github/workflows/release-metadata-tests.yml, which can reach the upstream
repository. The unit tests feed `git ls-remote` output in directly.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
from typing import Sequence

from release_metadata import MetadataError, UpstreamBase, load_upstream_base


def tag_commit(ls_remote_output: str, tag: str) -> str:
    """The commit `tag` names in `git ls-remote` output.

    An annotated tag is listed twice: the tag object, then the commit it points
    to with a `^{}` suffix. The commit is the one that counts.
    """
    ref = f"refs/tags/{tag}"
    direct = peeled = None
    for line in ls_remote_output.splitlines():
        sha, _, name = line.partition("\t")
        if name == ref:
            direct = sha
        elif name == f"{ref}^{{}}":
            peeled = sha
    commit = peeled or direct
    if commit is None:
        raise MetadataError(f"upstream has no tag {tag}")
    return commit


def check_package_revision(upstream: UpstreamBase, ls_remote_output: str) -> None:
    if not upstream.package_revision:
        raise MetadataError("UPSTREAM_BASE.json has no package_revision")
    tag = f"v{upstream.package_version}"
    expected = tag_commit(ls_remote_output, tag)
    if upstream.package_revision != expected:
        raise MetadataError(f"package_revision is {upstream.package_revision}, but upstream tag {tag} is {expected}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-base", type=Path, default=Path("UPSTREAM_BASE.json"))
    arguments = parser.parse_args(argv)
    try:
        upstream = load_upstream_base(arguments.upstream_base)
        tag = f"refs/tags/v{upstream.package_version}"
        result = subprocess.run(
            ["git", "ls-remote", "--tags", upstream.repository, tag, f"{tag}^{{}}"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise MetadataError(f"git ls-remote failed: {result.stderr.strip()}")
        check_package_revision(upstream, result.stdout)
    except MetadataError as exc:
        print(f"upstream baseline error: {exc}", file=sys.stderr)
        return 2
    print(f"package_revision matches upstream tag v{upstream.package_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
