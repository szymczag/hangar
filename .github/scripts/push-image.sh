#!/usr/bin/env bash
# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Push an image that is already built, trying three times.
#
#   push-image.sh <oci-layout-directory> <digest> <tag>...
#
# The build is not repeated: a second build of the same commit has another
# digest (its provenance records when it ran, and the Alpine packages may have
# changed), and one of the tags may already point to the first. Every attempt
# sends the same content, so whatever a failed attempt has published stays right.

set -euo pipefail

if [[ "$#" -lt 3 || ! "$2" =~ ^sha256:[a-f0-9]{64}$ ]]; then
  echo "Usage: push-image.sh <oci-layout-directory> <digest> <tag>..." >&2
  exit 2
fi

layout="$1"
digest="$2"
tags=("${@:3}")

push() {
  local tag published
  docker buildx imagetools create "${tags[@]/#/--tag=}" "oci-layout://${layout}@${digest}" || return 1
  for tag in "${tags[@]}"; do
    published=$(docker buildx imagetools inspect "$tag" --format '{{.Manifest.Digest}}') || return 1
    if [[ "$published" != "$digest" ]]; then
      echo "$tag points to $published, not to $digest" >&2
      return 1
    fi
  done
}

for attempt in 1 2 3; do
  if push; then
    echo "Published $digest as ${tags[*]}"
    exit 0
  fi
  if [[ "$attempt" -lt 3 ]]; then
    echo "::warning::Push attempt $attempt failed, trying again" >&2
    sleep $((attempt * 15))
  fi
done
echo "::error::Pushing ${tags[*]} failed after $attempt attempts" >&2
exit 1
