#!/usr/bin/env bash
# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Push an image that is already built, trying five times.
#
#   IS_RELEASE=true|false push-image.sh <oci-layout-directory> <digest> <tag>...
#
# The build is not repeated: a second build of the same commit has another
# digest (its provenance records when it ran, and the Alpine packages may have
# changed), and one of the tags may already point to the first. Every attempt
# sends the same content, so whatever a failed attempt has published stays right.
#
# The waits are 15, 30, 60 and 120 seconds. GHCR has refused a manifest because of
# layers it had stored up to seven seconds before, and nothing says how long that
# can last. A push that works does not wait.
#
# The tags of a release never move. If one already points to another image, for
# example because a job of a finished build was run again, nothing is pushed.
# The tags of a preview build do move.

set -euo pipefail

if [[ "$#" -lt 3 || ! "$2" =~ ^sha256:[a-f0-9]{64}$ || ! "${IS_RELEASE:-}" =~ ^(true|false)$ ]]; then
  echo "Usage: IS_RELEASE=true|false push-image.sh <oci-layout-directory> <digest> <tag>..." >&2
  exit 2
fi

layout="$1"
digest="$2"
tags=("${@:3}")

resolve() {
  docker buildx imagetools inspect "$1" --format '{{.Manifest.Digest}}'
}

require_unmoved_tags() {
  local tag existing
  for tag in "${tags[@]}"; do
    if existing=$(resolve "$tag" 2>&1); then
      if [[ "$existing" != "$digest" ]]; then
        echo "::error::$tag already points to $existing, and a release tag must not move to $digest. Publish a new version." >&2
        exit 1
      fi
    elif [[ "$existing" != *"$tag: not found" ]]; then
      echo "Could not tell whether $tag exists: $existing" >&2
      return 1
    fi
  done
}

push() {
  local tag published
  if [[ "$IS_RELEASE" == "true" ]]; then
    require_unmoved_tags || return 1
  fi
  docker buildx imagetools create "${tags[@]/#/--tag=}" "oci-layout://${layout}@${digest}" || return 1
  for tag in "${tags[@]}"; do
    published=$(resolve "$tag") || return 1
    if [[ "$published" != "$digest" ]]; then
      echo "$tag points to $published, not to $digest" >&2
      return 1
    fi
  done
}

for attempt in 1 2 3 4 5; do
  if push; then
    echo "Published $digest as ${tags[*]}"
    exit 0
  fi
  if [[ "$attempt" -lt 5 ]]; then
    echo "::warning::Push attempt $attempt failed, trying again" >&2
    sleep $((15 << (attempt - 1)))
  fi
done
echo "::error::Pushing ${tags[*]} failed after $attempt attempts" >&2
exit 1
