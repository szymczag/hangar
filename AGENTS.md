# Agent Development Guide

## Git Workflow

- Every new task MUST start on a new, dedicated branch created from the latest intended base branch.
- Before changing files, verify the current branch, worktree status, base branch, and associated pull request. Do not begin new work on a default branch, detached HEAD, merged pull-request branch, deleted remote branch, or a branch used by another task.
- Use one branch and one pull request per task. Keep unrelated changes out of the branch and PR.
- Use a descriptive branch name such as `fix/<topic>`, `feat/<topic>`, `docs/<topic>`, or `chore/<topic>`.
- Push the task branch and open or update its pull request after implementation and verification. Do not push task commits directly to the base branch.
- If the worktree already contains changes when a new task begins, do not carry them onto a new branch or mix them into the task implicitly. Determine their ownership and ask the user whether to preserve, commit, stash, or separate them before proceeding.
- Treat the branch and pull request as the deployment unit: changes must be reviewed, tested, and merged through the PR workflow before release.

### Parallel Agent Sessions

- Use one Git worktree per active agent session. Two sessions MUST NOT share or modify the same working directory.
- Keep the primary checkout clean and use it only to fetch, inspect, and create task worktrees. Do not implement features in the primary checkout while parallel sessions are running.
- Before starting a session, run `git worktree list` and verify that its branch and directory are not owned by another active session.
- Create each independent task worktree from the latest intended base, for example: `git worktree add .local/worktrees/<task> -b <type>/<topic> origin/<base>`.
- Start the agent with its working directory set to the task worktree. All edits, tests, commits, pushes, and PR operations for that task must remain in that worktree.
- Do not switch branches, stash changes, clean files, reset state, or remove a worktree owned by another session.
- Give concurrent Docker Compose stacks a unique `COMPOSE_PROJECT_NAME`. Use separate host ports, `.env` files, databases, caches, and other mutable runtime state when those resources are exposed outside the Compose project.
- When one task depends on another, use stacked branches and PRs: create the dependent branch from the prerequisite branch, target its PR at the prerequisite branch, then rebase and retarget it after the prerequisite merges.
- Create independent tasks directly from the shared base branch. Resolve migration numbers and other merge-order conflicts by rebasing the later PR before merge.
- Remove a task worktree only after its session has stopped and its work is committed, preserved, or merged. Then run `git worktree prune` to clean stale metadata.

### Local Workstation State

- Keep workstation-only instructions, linked worktrees, rescue artifacts, and other local state under `.local/`. Git ignores this directory; never force-add or commit its contents.
- Before starting a task, identify the primary checkout from the first `worktree` entry returned by `git worktree list --porcelain`. If `<primary-checkout>/.local/AGENTS-addon.md` exists, read it before making changes.
- Treat the local addendum as supplemental instructions. It must not weaken or override this file, repository security requirements, or higher-priority instructions.
- Store active linked worktrees under `<primary-checkout>/.local/worktrees/<task>` instead of `/tmp` or an untracked sibling directory.
- Preserve uncertain local material under `<primary-checkout>/.local/rescue/` before cleaning a checkout or removing a worktree.
- Remember that Git ignore rules are not a security boundary. Protect sensitive local files with appropriate filesystem permissions and never store production credentials in rescue artifacts.

## Commands

- `pnpm dev` - Start all dev servers (web:3000, admin:3001)
- `pnpm build` - Build all packages and apps
- `pnpm check` - Run all checks (format, lint, types, branding, brand assets, release notes, React runtime contracts)
- `pnpm check:lint` - OxLint across all packages
- `pnpm check:types` - TypeScript type checking
- `pnpm fix` - Auto-fix format and lint issues
- `pnpm turbo run <command> --filter=<package>` - Target specific package/app
- `pnpm vr` - Build web, admin and space, start the visual regression stack and run `apps/visual-tests` against it

## Reading CI

A green tick is not the report. Two checks are advisory: they publish findings
and still pass, so reading only the check list throws that information away.

- **React Doctor** posts its findings as a pull request comment and as inline
  review comments; the check line shows only a score. Read it with
  `gh pr view <number> --comments` once CI settles, before calling a pull
  request ready, and either fix what it names or say why not. On a push to
  `preview` it scans the whole project instead of the diff, which is where the
  standing backlog is visible rather than the diff's slice of it.
- **CodeQL** shows as one tick; the findings are code scanning alerts. Read them
  with `gh api repos/<owner>/<repo>/code-scanning/alerts` (query parameters can
  trip a scope check — the bare path works), and check that anything dismissed
  was dismissed for a reason that still holds.

**Security scan** is a gate, not advisory, but its nightly image job reads
differently from the rest. It scans the images of the latest published GitHub
Release, nightly and right after each release. Its findings are packages
inside those images, mostly Alpine OS packages, which Dependabot never sees.
They land as code scanning alerts (categories `trivy-image-*`) and in the one
open issue labelled `security-scan`. The workflow keeps that issue current and
closes it when the latest release scans clean. A red image job either has
findings or could not scan, and its log says which. The fix is a new release:
release builds refresh the Alpine packages, and anything else needs its
pinned version raised. Dependabot alerts cover only the npm and pip
manifests.

Accepted Trivy findings live in `.trivyignore.yaml`, vulnerabilities under
`vulnerabilities:` and secret-scanner findings under `secrets:`; each entry has
a statement naming its evidence and an `expired_at` at most 180 days ahead. A
secret entry names the Trivy rule id (e.g. `private-key`) and must list the
exact file paths it covers, absolute as Trivy reports image files
(`/app/apps/...`); globs, directories and repository-wide secret exceptions are
rejected. Trivy matches a secret exception by rule and file only, so it hides
that rule anywhere in the file: say so in the statement. Secret findings from
the image scan reach code scanning only, not the gate or the `security-scan`
issue. A red **Trivy exceptions (expiry)** job means an entry lapsed or is
malformed: re-check its statement, then renew or remove it. Do not push the
date out without re-checking.

**Upstream watch** runs weekly and keeps one open issue labelled
`upstream-sync` listing upstream releases and security advisories newer than
`UPSTREAM_BASE.json`. FORK.md describes how that issue is worked off.

Four render-time formatter warnings and two complexity warnings reached a
release because both were read as pass/fail.

## Code Style

- **Imports**: Use `workspace:*` for internal packages, `catalog:` for external deps
- **TypeScript**: Strict mode enabled, all files must be typed
- **Formatting**: oxfmt, run `pnpm fix:format`
- **Linting**: OxLint with shared `.oxlintrc.json` config
- **Naming**: camelCase for variables/functions, PascalCase for components/types
- **Error Handling**: Use try-catch with proper error types, log errors appropriately
- **State Management**: MobX stores in `packages/shared-state`, reactive patterns
- **Testing**: All features require unit tests, use existing test framework per package
- **Components**: Primitives come from `@makeplane/propel` (`packages/makeplane-propel`, the source recovered from the
  published package; its `src/` is never edited by hand, see its README); composite and Plane-specific components live in
  `@plane/blocks` (`packages/blocks`, subpath imports only, e.g. `@plane/blocks/toast`). Neither has a Storybook: screens
  are checked with Playwright stories in `apps/visual-tests` (`pnpm vr`)

## Kubernetes Chart Documentation

- Every change under `charts/hangar/**` MUST include a substantive update to
  `docs/kubernetes/README.md` in the same pull request. This applies to chart
  metadata, templates, values, schemas, dependencies, examples, scripts, and tests.
- Release-preparation changes MUST update `docs/kubernetes/README.md` with the exact
  product version, chart version, Git tag, OCI chart reference, compatibility
  boundary, and previous-release information for that release.
- Review the rest of `docs/kubernetes/` and `charts/hangar/README.md` for affected
  instructions whenever the chart contract or operator workflow changes. Update
  every affected page; changing only the landing page is not sufficient when other
  guidance has become inaccurate.
- Do not satisfy the documentation requirement with whitespace, formatting-only,
  or unrelated edits. A Kubernetes chart or release change is incomplete until the
  documentation describes the resulting operator-visible behavior accurately.

## Backend dependencies (uv)

`apps/api` dependencies are managed with [uv](https://docs.astral.sh/uv/): declared in `apps/api/pyproject.toml`, pinned with hashes in `apps/api/uv.lock` (commit both). Groups: `dev` and `test` (installed by default; they use `psycopg-binary`), `production` (gunicorn and the source-built `psycopg-c`; production image only). The fork's own dependencies (python3-saml, xmlsec, webauthn, python-magic, mistune) are project dependencies; `plane/tests/unit/test_security_dependencies.py` fails if one is dropped. Lint config stays in `apps/api/pyproject.toml`.

- uv must be exactly the `required-version` in `apps/api/pyproject.toml` (`uv self update <version>`); bump it together with the digest-pinned uv image in both API Dockerfiles
- Set up a local env: `cd apps/api && uv sync`
- Inside the dev/test containers, always pass `--inexact` (`uv sync --inexact`): uv targets the image's system Python there, and an exact sync would uninstall pip
- Add or upgrade a dependency: `uv add <pkg>==<version>` (or `--group test`/`--group dev`), or edit `pyproject.toml` and run `uv lock`
- Run tools: `uv run python manage.py ...`, `uv run ruff check .`
- The production image has no pip: uv installs the production group at build time and is not shipped

## Backend tests (Docker)

The Django/pytest suite for `apps/api` runs in an isolated stack defined by `docker-compose-test.yml` at the repo root.

Prereq (once): `./setup.sh` — generates `apps/api/.env` from `.env.example`.

- Full suite: `docker compose -f docker-compose-test.yml run --rm --build api-tests pytest`
- Subset: `docker compose -f docker-compose-test.yml run --rm api-tests pytest -m unit`
- Parallel, as CI runs it: `docker compose -f docker-compose-test.yml run --rm --build -e AWS_S3_ENDPOINT_URL=http://storage.invalid:9000 api-tests pytest -n 4 --dist loadfile -m "not storage" --ignore=plane/tests/contract/app/test_todoist_import_app.py --ignore=plane/tests/unit/ext/test_import_storage.py --ignore=plane/tests/unit/ext/test_todoist_import_execution.py --ignore=plane/tests/unit/ext/test_todoist_import_tasks.py` (`--reuse-db` keeps one database per worker; each worker also gets its own Redis database; the endpoint never resolves, so a test that reaches real object storage without the `storage` mark fails; the Todoist importer tests run as their own CI jobs)
- Real object storage, as CI runs it: `docker compose -f docker-compose-test.yml run --rm --build api-tests pytest -m storage`
- Teardown: `docker compose -f docker-compose-test.yml down -v`

See `apps/api/tests/RUNNING_TESTS.md` for the full walkthrough and troubleshooting; see `apps/api/tests/TESTING_GUIDE.md` for test conventions and fixtures.
