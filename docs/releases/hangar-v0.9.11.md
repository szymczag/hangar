## Security and privacy

`0.9.11` is a maintenance release. These notes cover everything it brings
compared with `0.9.10`: four JavaScript dependencies raised past their
advisories, and the upstream base recorded as Plane 1.5.3, with the nine
upstream advisories published with it assessed. None of the advisories affects
Hangar. It has the code of its release candidate, `0.9.11-rc.1`.

**Four JavaScript dependencies are raised past their advisories.** axios,
domutils, sanitize-html and postcss-selector-parser each move to their lowest
patched release, and none of the advisories reaches Hangar's code:

- axios 1.20.0 to 1.21.0 (GHSA-6746-99mh-37fc, high: an uncaught exception
  while the fetch adapter cleans up its signal, once `Object.prototype` is
  already polluted). Not affected: the web, space, admin and live apps keep
  axios' default adapter order, so browsers use XHR and live uses `http`, and
  the fetch adapter never runs.
- domutils 4.0.2 and 3.2.2 to 4.1.0 (GHSA-42h4-gpjh-8xhf and
  GHSA-67qx-9g9r-35qr, high; GHSA-qx47-vpjg-465w, GHSA-f3vc-4w2g-4762,
  GHSA-5pwf-qwq7-cwxj and GHSA-pvqx-4ghw-x6gp, moderate: CPU and stack
  exhaustion on deeply nested or wide documents). Not affected: the only
  runtime path is the shared utilities' sanitize-html, which uses only
  htmlparser2's streaming parser; the vulnerable domutils functions are
  reached only through htmlparser2's DOM and feed helpers, which Hangar does
  not call.
- sanitize-html 2.18.1 to 2.18.2 (GHSA-8g6g-w2rq-xcmc, moderate: a
  `javascript:` URI through an SMIL `attributeName`). Not affected: the HTML
  sanitizer allows no tags, and no caller of the empty-HTML check allows SVG
  or SMIL elements.
- postcss-selector-parser 6.1.5 to 6.1.6 (GHSA-67xj-gfww-g738, moderate:
  quadratic selector parsing). Not affected: it runs only at build time, on
  the repository's own CSS.

**The image scan findings of release 0.9.10 are cleared.** The `live` and
`space` images of `0.9.10` carry axios 1.20.0 and domutils 4.0.2, which the
release image scan reports as fixable HIGH findings (CVE-2026-139876 for axios,
CVE-2026-145164 and CVE-2026-145165 for domutils; issue #687). They are the
advisories above, which do not reach Hangar's code. The scan of the
`0.9.11-rc.1` images, which have this release's code, found no fixable HIGH or
CRITICAL vulnerability, so the issue is closed, and the stack test found only
axios 1.21.0 and domutils 4.1.0 in the `live` and `space` images.

New tests pin the sanitizer's behaviour: tag stripping, script and style
removal, an SVG `animate` element with a crafted `attributeName`, and markup
nested 5000 levels deep.

**The upstream base moves to release 1.5.3.** The build identity dialog reads
"Built on Plane 1.5.3 (940e27cb)", the commit the v1.5.3 tag names. Plane
1.5.3 has the same tree as its release candidate 1.5.3-rc1, whose fixes
`0.9.9` took or assessed, so no upstream code changes.

**Nine upstream advisories are assessed, and none affects Hangar.** Upstream
published them on 2026-12-18 and 2026-12-19. Seven never applied to Hangar,
whose rules already refused what they describe, and two were fixed in
`0.9.7`. An existing test pins each one:

| Advisory            | Severity | Hangar                                                                            |
| ------------------- | -------- | --------------------------------------------------------------------------------- |
| GHSA-3mh8-m6p6-xq59 | high     | Not affected: an invitation update accepts only a role up to the requester's own  |
| GHSA-p5pc-6jf9-9vw8 | medium   | Not affected: every live connection checks the user's page access through the API |
| GHSA-fq9v-9wvw-v6cf | medium   | Not affected: `deleted_at`, `archived_at` and `sequence_id` are read-only         |
| GHSA-9xfg-jc56-rpfr | low      | Not affected: restricted guests see only their own pages, also through live       |
| GHSA-hv5g-8mxm-8262 | low      | Fixed in `0.9.7`: page images follow the page's guest rule                        |
| GHSA-rjjj-39cp-p75r | low      | Not affected: a draft's images are served only to its creator                     |
| GHSA-j9rj-m6v5-qq97 | medium   | Not affected: a cover or logo names only its own project's or workspace's asset   |
| GHSA-55gq-rf47-9pqx | medium   | Not affected: PDF export fetches images only from public addresses                |
| GHSA-mvv8-c5qx-pm5g | low      | Fixed in `0.9.7`: restricted guests cannot react to work items they cannot see    |

No other security or privacy behaviour changes.

## Migrations and compatibility

No migration. This release adds no database, `ext` or license migration
compared with `0.9.10`, and the migrations lockfile is unchanged, so the
upgrade needs no downtime for the schema. It adds no background task and
changes no task's arguments, so the workers need not be stopped before the
API, and the queue need not be drained before a rollback to `0.9.10`.

No setting changes. The upgrade adds nothing to `plane.env`, and the Compose
and Swarm deployment contract is that of `0.9.10`: the services,
`variables.env` and the installers' questions are unchanged. The Compose file
changes as it does in every release: its header names `v0.9.11`, and it
pins the Hangar images to this release's digests. The Helm chart's templates,
schema, values and Secrets are those of `0.9.10`; only its version, its image
digests and its README change, so the values need no change and the
ConfigMaps stay the same.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.10`:

- `web`, `space`, `admin` and `live` carry the raised axios, domutils and
  sanitize-html; `web` also shows the Plane 1.5.3 base in the build identity
  dialog, and its in-app release notes name this release;
- the `api` code and the `proxy` code are unchanged (the Celery workers, the
  scheduler and the migrator run the `api` image);
- the all-in-one image bundles all of these.

Upgrade from `0.9.10` or `0.9.11-rc.1`. The upgrade runs no migration and
changes only the images and the version. The installers pick `0.9.11` on
their own as the latest stable release, but the `0.9.10` script refuses a
newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.11`, verifies it and changes
   nothing if a check fails. It checks the Cosign signature of `SHA256SUMS`
   only when `cosign` is installed; without it, it prints a `WARNING` and
   compares the script only with the `SHA256SUMS` downloaded beside it. Add
   `HANGAR_REQUIRE_SIGNATURE=1` to make the signature check mandatory: without
   Cosign the command then refuses and leaves the old script in place.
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
   `0.9.11`, the latest stable release.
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

Use the `v0.9.11` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.11`; the values need no
change, and the workers need not be stopped first. Upgrading from a release
older than `0.9.10`, including `0.9.10-rc.1`, also brings what the [`0.9.10`
notes](hangar-v0.9.10.md) and the releases before it describe; read them first.
In particular, `0.9.10` adds the `ext.0040` and `ext.0041` migrations, requires
an active-trainer assignee on every Workshop, withdraws the future calendar
invitations of archived and deleted Workshops and describes the direct upgrade
from `0.1.0`, with `HANGAR_ROTATE_SECRET_KEY=1` when `SECRET_KEY` is a template
value.

Product version is `v0.9.11`, Git tag `hangar-v0.9.11`, Helm chart version
`0.9.11`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.11`.

## Known limitations and rollback

**Tested on the release candidate.** `0.9.11-rc.1`, which has this release's
code, passed the stack test on Compose, upgraded from `0.9.10` with the
installer after `update-script`, which installed a script byte-identical to the
verified release asset. The release assets matched `SHA256SUMS`, Cosign verified
the signature against the tag workflow, and the six pulled images matched the
published digests. `plane.env` changed only in `APP_RELEASE`. The migrator
printed "No migrations to apply.", `migrate --check` passed and
`makemigrations --check` reported no changes. The build identity dialog read
"v0.9.11-rc.1 · Built on Plane 1.5.3 (940e27cb)". The `live` and `space` images
carried only axios 1.21.0 and domutils 4.1.0. The Workshop checks passed: the
type change to Workshop with its checklist, app and v1 creation, the guest
intake submission and the trainer rules three times, and a sample of the other
Workshop and regression scenarios once. The database logged no `ERROR` line and
no deadlock, amcheck passed on every btree index, the API answered no 5xx, and
the API, the workers and live logged no traceback. Not tested in this pass: the
other Workshop scenarios more than once, the UI checks, live collaboration and
the earlier releases' regression scenarios, real Google Calendar writeback,
Swarm, Helm (covered only by the preflight Helm end-to-end test), the all-in-one
image and a restore of the backup.

The known behaviour of the Workshop Planner that the `0.9.10`
[release notes](hangar-v0.9.10.md#known-limitations-and-rollback) list still
applies: a checklist template other than the default is added on top of the
default checklist, and dates and times in the capacity screens do not follow
the app language yet.

The known limitations of `0.9.9`, which the `0.9.10`
[release notes](hangar-v0.9.10.md#known-limitations-and-rollback) repeat, still
apply:

- After the live server closes a page as too large or nested too deeply, live
  collaboration on that page stays off in that tab until it is reloaded or
  another page is opened, even once Ctrl+S has saved the reduced page. Until
  then other editors' changes do not appear and the header shows "Connection
  lost"; nothing is saved on its own until Ctrl+S has saved the reduced page,
  and from then on changes are saved over HTTP every 30 seconds. Reloading
  the page resumes live collaboration.
- A page nested deeper than 256 levels cannot be saved until its nesting is
  reduced. The banner names lists, tables and callouts but not which part of
  the page is too deep.
- The all-in-one image's `plane.env` does not list `ISSUE_EXPORT_RATE_LIMIT`,
  and it sets `UNBOUND_IMAGE_SWEEP=dry-run` in its own `/app/plane.env`, which
  it exports over the container environment, so `-e` cannot change the sweep;
  mount your own `/app/plane.env` to set it. The same holds for
  `MINIO_ENDPOINT_SSL`.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.10`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.10 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run
`HANGAR_RELEASE=v0.9.10 ./swarm.sh upgrade`; name the `v0.9.10` all-in-one
image, because the `stable` tag now points to `0.9.11`; on Kubernetes run
`helm upgrade` with `--version 0.9.10`. The release check in this release's
script never refuses an older release, so it does not stand in the way of a
rollback. A rollback changes no data. It brings back the earlier axios,
domutils, sanitize-html and postcss-selector-parser, which the advisories above
do not affect either, the `live` and `space` images that the image scan flags
for them, and the build identity dialog naming Plane 1.5.2 (15b99aa0).

Rolling back further, to `0.9.9`, works as the [`0.9.10`
notes](hangar-v0.9.10.md#known-limitations-and-rollback) describe. Rolling back
to `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`,
`0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`,
`0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not
supported, because they are superseded.
