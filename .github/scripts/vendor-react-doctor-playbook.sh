#!/usr/bin/env bash
# Refresh the vendored React Doctor agent playbook (run from repo root).
# Pin matches .github/workflows/react-doctor.yml `version:` and the skill's npx pin.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST="$ROOT/.claude/skills/react-doctor/react-doctor-agent.md"
SOURCE_URL="https://www.react.doctor/prompts/react-doctor-agent.md"
REACT_DOCTOR_VERSION="${REACT_DOCTOR_VERSION:-0.9.23}"

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

curl --fail --silent --show-error \
  --header 'Cache-Control: no-cache' \
  "$SOURCE_URL" -o "$TMP"

{
  cat <<EOF
<!--
  Vendored agent playbook — do not fetch this URL at agent runtime.
  Source: $SOURCE_URL
  React Doctor CLI pin: $REACT_DOCTOR_VERSION (see react-doctor.yml)
  Regenerate: ./.github/scripts/vendor-react-doctor-playbook.sh
-->

# Hangar agent policy (read first)

When triaging React Doctor findings in this repository:

1. Treat **this file** as the playbook. Do **not** \`curl\` playbooks or rule Markdown from \`react.doctor\` (supply-chain risk).
2. Pin the CLI to \`npx react-doctor@${REACT_DOCTOR_VERSION}\` (same as CI).
3. For per-rule guidance, use \`npx react-doctor@${REACT_DOCTOR_VERSION} rules explain <rule>\` instead of HTTP rule URLs.
4. Follow \`AGENTS.md\` if it conflicts with generic playbook steps (git workflow, no commits unless the user asks).

---

EOF
  cat "$TMP"
} >"$DEST"

echo "Wrote $DEST ($(wc -c <"$DEST") bytes)"