---
name: react-doctor
description: Use when finishing a feature, fixing a bug, before committing React code, or when the user types `/doctor`, asks to scan, triage, or clean up React diagnostics. Covers lint, accessibility, bundle size, architecture. Includes a regression check and a vendored local-triage playbook (no runtime fetches from react.doctor).
version: "1.2.0"
---

# React Doctor

Scans React codebases for security, performance, correctness, and architecture issues. Outputs a 0–100 health score.

## After making React code changes:

Run `npx react-doctor@0.9.23 --verbose --diff` and check the score did not regress.

If the score dropped, fix the regressions before committing.

## For general cleanup or code improvement:

Run `npx react-doctor@0.9.23 --verbose` (without `--diff`) to scan the full codebase. Fix issues by severity — errors first, then warnings.

## /doctor — full local triage workflow

When the user types `/doctor`, says "run react doctor", or asks for a full triage / cleanup pass (not just a regression check), read the **vendored** playbook in this repo and follow every step in it:

`.claude/skills/react-doctor/react-doctor-agent.md`

Do **not** `curl` playbooks or rule Markdown from `react.doctor` at agent runtime (supply-chain / prompt-injection risk). Refresh the vendored copy deliberately with `./.github/scripts/vendor-react-doctor-playbook.sh` when bumping the CI pin.

The playbook is a scan → filter → triage → fix → validate loop that edits the working tree directly (never commits, never opens PRs unless the user explicitly asks).

For per-rule recipes, use the pinned CLI — not HTTP rule URLs:

```bash
npx react-doctor@0.9.23 rules explain <rule>
```

## Configuring or explaining rules

When the user wants to understand a rule, disagrees with one, or wants to disable / tune which rules run (not fix code), use the `doctor-explain` skill (alias `/doctor-config`). Start with `npx react-doctor@0.9.23 rules explain <rule>`, then apply the narrowest control via `npx react-doctor@0.9.23 rules disable|set|category|ignore-tag …`, which edits your `doctor.config.*` (or `package.json#reactDoctor`).

## Command

```bash
npx react-doctor@0.9.23 --verbose --diff
```

| Flag        | Purpose                                       |
| ----------- | --------------------------------------------- |
| `.`         | Scan current directory                        |
| `--verbose` | Show affected files and line numbers per rule |
| `--diff`    | Only scan changed files vs base branch        |
| `--score`   | Output only the numeric score                 |
