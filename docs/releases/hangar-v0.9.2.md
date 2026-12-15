## Security and privacy

`0.9.2` is a security release. These notes cover everything it brings
compared with `0.9.1`.

**Behaviour change: the v1 API returns a person's email address only to
workspace members above guest and to that person.** In `0.9.1`, the v1
project member endpoints already left out `email` for a workspace guest, but
other v1 responses still carried email addresses: the users that `expand=`
adds (such as `assignees`, `created_by`, `updated_by`, `actor`, `owned_by`,
`members`, `project_lead`, `default_assignee` and `user`) and an intake work
item's `source_email`. The rule also covers invitation addresses, which the
v1 API returns only to workspace admins. Now, in every v1 (`/api/v1/`)
response:

- every field that holds a person's email address, at any `expand=` depth, is
  returned only to a caller who is an active member of the workspace in the
  URL with a role above guest. The caller's workspace role decides, not their
  project role;
- a caller always gets their own address. On the project member endpoints a
  workspace guest now gets their own `email` and no one else's; in `0.9.1` they
  got none;
- a route without a workspace in its URL returns only the caller's own
  address;
- workspace members and admins get the same responses as before.

Webhook payloads still carry the email addresses of the users they include,
because only workspace admins can configure webhooks. The
[authorization model](../authorization-model.md#email-addresses-in-api-responses)
describes the rule.

The bundled Caddy in the `proxy` and all-in-one images is raised from 2.11.7 to
2.11.9 and is now built with Go 1.27.5. This picks up the Caddy advisories
fixed in 2.11.8 and 2.11.9 (GHSA-q34h-28rj-5hjm, GHSA-9cr8-wmhh-39pm,
GHSA-f278-mgc7-46j3, GHSA-r766-rf9f-588h, GHSA-25cw-38mq-q7m6,
GHSA-69hv-5jfc-mvmv and GHSA-jf74-f69g-hcj9) and the Go advisories fixed in
1.27.5 (CVE-2026-97044, CVE-2026-97047, CVE-2026-97048, CVE-2026-97049,
CVE-2026-97050 and CVE-2026-97053). Inside Caddy, `golang.org/x/net` is raised
to v0.64.0 for CVE-2026-97044 and CVE-2026-97047, and with it
`golang.org/x/crypto` to v0.60.0 and `golang.org/x/text` to v0.44.0. The Caddy
advisories concern configurations the bundled Caddyfiles do not have, such as
FastCGI, client certificates, a host-based `root` or path rules on file
matches; most of the Go fixes are in the HTTP server and reverse proxy that
serve every request. The image build checks the Caddy and Go versions and
each raised module version.

## Migrations and compatibility

Upgrade notes. Read these before you upgrade from `0.9.1`:

1. **v1 API clients that use a workspace guest's API key no longer get other
   people's email addresses.** An integration that reads `email` from
   expanded users or `source_email` from intake work items with such a key
   gets the field only for the key's own user. Use a key of a workspace
   member or admin if the integration needs them, and treat the field as
   optional. A guest's key now gets its own `email` from the project member
   endpoints.
2. **The bundled proxy follows Caddy 2.11.8 and 2.11.9.** This applies on
   Compose, Swarm and the all-in-one image, where the bundled proxy serves
   requests. The Helm chart does not deploy the proxy; on Kubernetes the
   ingress or gateway applies the upload limit. These changes reach requests
   that pass through the bundled proxy:
   - an upload whose `Content-Length` exceeds `FILE_SIZE_LIMIT` is refused with
     413 before its body is read. The limit is the same;
   - a request with an invalid host, such as one made only of dots, gets 400
     before any route runs;
   - in the all-in-one image, a `try_files` candidate that ends in `/` matches
     only a directory, as its configuration intends.
3. **No new background task.** This release adds no Celery task and changes
   no task's arguments, so the workers need not be stopped before the API. The
   webhook delivery task renders its payload as before.

No migration. This release adds no database or license migration compared
with `0.9.1`, and the migrations lockfile is unchanged. The Helm chart does not
change: its templates, values, schema and Secrets are those of `0.9.1`. The
Compose and Swarm deployment contract does not change either: the services,
settings and `variables.env` keys are those of `0.9.1`. The Compose file
changes as it does in every release: its header names `v0.9.2`, and it
pins the Hangar images to this release's digests. Each release builds all seven
Hangar images (`web`, `admin`, `space`, `live`, `api`, `proxy` and the
all-in-one `aio`) afresh, with the release's version and refreshed Alpine
packages, so every image digest changes. Of the application code, compared
with `0.9.1`:

- `api` carries the email address rule (the Celery workers, the scheduler and
  the migrator run the `api` image);
- `proxy` carries Caddy 2.11.9, built with Go 1.27.5, and the raised modules;
- the all-in-one image bundles both;
- the `web`, `admin`, `space` and `live` code is unchanged.

`setup.sh` and `swarm.sh` are unchanged since `0.9.1`, apart from the release
each names (`SCRIPT_RELEASE`), which the release workflow writes into them.
The in-app release notes in the web app name this release.

Before you upgrade, check any integration that uses the v1 API with a
workspace guest's API key against the first upgrade note.

Upgrade from `0.9.1`. The installers pick `0.9.2` on their own as the latest
stable release, but the `0.9.1` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.2`, verifies it and changes
   nothing if a check fails. It checks the
   Cosign signature of `SHA256SUMS` only when `cosign` is installed; without
   it, it prints a `WARNING` and compares the script only with the
   `SHA256SUMS` downloaded beside it. Add `HANGAR_REQUIRE_SIGNATURE=1` to make
   the signature check mandatory: without Cosign the command then refuses and
   leaves the old script in place.
2. On Compose, back up before you upgrade: run `./setup.sh backup` while the
   services are running and keep `plane-app/plane.env` with it
   (`install -m 600 plane-app/plane.env plane-app/backup/<folder>/plane.env`).
   The upgrade takes no backup itself. Be aware that `setup.sh backup` copies
   the running database's data directory rather than dumping it, so the copy is
   not guaranteed to be consistent: take it while nobody uses the instance, and
   keep a `pg_dump` beside it as
   [Backup Data](../../deployments/cli/community/README.md#backup-data-docker-compose)
   shows. Swarm has no backup action; back up the volumes on the node that
   holds them.
3. Run `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks
   `0.9.2`, the latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release)
   before `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells
   you what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5.

Use the `v0.9.2` all-in-one image, which the `stable` tag now also points to, or
on Kubernetes run `helm upgrade` with `--version 0.9.2`; the values need no
change and the workers need not be stopped first. Upgrading from a release older
than `0.9.1`, including `0.9.1-rc.1`, also brings what the
[`0.9.1` notes](hangar-v0.9.1.md) and the releases before it describe; read them
first. In particular, an upgrade from `0.8.0` or earlier stops the workers
before the API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.2-rc.1`, nothing changes but the version: `0.9.2` is built from
the `0.9.2-rc.1` source with its own release notes, and no application code
changes since the candidate. The chart, the deployment contract and the images'
code are those of `0.9.2-rc.1`, and there is no migration. Upgrade by the stable
path above, because the candidate's script refuses `0.9.2` as a newer release:
on Compose and Swarm run `./setup.sh update-script`, back up, run
`./setup.sh upgrade`, then on Compose `./setup.sh start`. The workers need not
be stopped first. Use the `v0.9.2` all-in-one image, or on Kubernetes run
`helm upgrade` with `--version 0.9.2`; the values need no change.

Product version is `v0.9.2`, Git tag `hangar-v0.9.2`, Helm chart version
`0.9.2`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.2`.

## Known limitations and rollback

`0.9.2-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.2`. The
previous stable release, for upgrades and rollback, is `0.9.1`. The release
pipeline qualifies the Compose upgrade from `0.9.1` before it publishes this
release: `0.9.1` is installed from its release assets, filled with data,
backed up, upgraded with this release's script, and the backup is restored into
a fresh installation.

The known limitations of `0.9.1`, which its
[release notes](hangar-v0.9.1.md#known-limitations-and-rollback) list, still
apply, except the first one it adds: v1 `expand=` no longer returns other
people's email addresses to a workspace guest. In addition:

- The email address rule covers the v1 API (`/api/v1/`). The web app's own
  API keeps its own rules, which the
  [authorization model](../authorization-model.md) describes.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.1`** needs no schema change and no change to the Helm
values: only the images change. An all-in-one installation that follows the
`stable` tag has to name `v0.9.1` to roll back, because `stable` now points to
`0.9.2`. This release adds no background task, so the queue need not be
drained first. Everything created on this release stays
readable there. On Compose run `HANGAR_RELEASE=v0.9.1 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run
`HANGAR_RELEASE=v0.9.1 ./swarm.sh upgrade`; use the `v0.9.1` all-in-one image,
or on Kubernetes run `helm upgrade` with `--version 0.9.1`. The release check
in this release's script never refuses an older release, so it does not stand
in the way of a rollback.

Rolling back brings back other people's email addresses for a workspace
guest's API key in expanded users and intake `source_email`, no own `email`
for a guest on the project member endpoints, and, on Compose, Swarm and the
all-in-one image, Caddy 2.11.7 built with Go 1.27.4, with `golang.org/x/net`
v0.62.0, `golang.org/x/crypto` v0.58.0 and `golang.org/x/text` v0.43.0 and the
advisories above. Rolling back to `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or
`0.9.0-rc.2` is not supported, because they are superseded.
