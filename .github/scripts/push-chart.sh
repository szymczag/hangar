#!/usr/bin/env bash
# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Publish the Helm chart of a release, trying five times (see push-image.sh for
# the waits), and print its digest.
#
#   push-chart.sh <package.tgz> <registry/path/chart:version>
#
# A published chart version never changes. Packing the chart again, as a second
# run of the job does, gives another digest, so a version that exists before this
# script has pushed anything stops it. After a push of its own that seemed to
# fail, the version may exist, but only with this very package: pushing that
# again gives the same digest.

set -euo pipefail

if [[ "$#" -ne 2 || ! -f "$1" || ! "$2" =~ ^[^:]+(:[0-9]+)?/[^:]+:[^:/]+$ ]]; then
  echo "Usage: push-chart.sh <package.tgz> <registry/path/chart:version>" >&2
  exit 2
fi

package="$1"
chart="$2"
package_digest="sha256:$(sha256sum "$package" | cut -d ' ' -f 1)"
pushed=false

require_unpublished_version() {
  local existing
  if existing=$(docker buildx imagetools inspect --raw "$chart" 2>&1); then
    if [[ "$pushed" != "true" || "$existing" != *"\"$package_digest\""* ]]; then
      echo "::error::$chart is already published, and a published chart must not change. Publish a new version." >&2
      exit 1
    fi
  elif [[ "$existing" != *"$chart: not found" ]]; then
    echo "Could not tell whether $chart exists: $existing" >&2
    return 1
  fi
}

push() {
  local output digest published
  require_unpublished_version || return 1
  pushed=true
  output=$(helm push "$package" "oci://${chart%/*}" 2>&1) || { printf '%s\n' "$output" >&2; return 1; }
  printf '%s\n' "$output" >&2
  digest=$(printf '%s\n' "$output" | awk '$1 == "Digest:" && !digest { digest = $2 } END { print digest }')
  if [[ ! "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]; then
    echo "Helm did not return a valid OCI chart digest" >&2
    return 1
  fi
  published=$(docker buildx imagetools inspect "$chart" --format '{{.Manifest.Digest}}') || return 1
  if [[ "$published" != "$digest" ]]; then
    echo "$chart points to $published, not to $digest" >&2
    return 1
  fi
  echo "$digest"
}

for attempt in 1 2 3 4 5; do
  if push; then
    exit 0
  fi
  if [[ "$attempt" -lt 5 ]]; then
    echo "::warning::Push attempt $attempt failed, trying again" >&2
    sleep $((15 << (attempt - 1)))
  fi
done
echo "::error::Pushing $chart failed after $attempt attempts" >&2
exit 1
