## Security and privacy

`0.9.6` is a maintenance release. These notes cover everything it brings
compared with `0.9.5`: two fixes to how the web app keeps an open workspace
on screen, and updated dependency pins. This is its first release candidate.

**After a limit close, coming back online no longer reconnects the page.**
This resolves the `0.9.5` known limitation of the same name. In `0.9.5`, when
the network came back, the web app reloaded the workspace's member
information and showed a loading spinner in place of the open screen while it
did. That reopened the page: after the live server had closed it as too large
(`document_too_large`) or nested too deeply (`document_too_deep`), the browser
connected to the live server again, the live server stored the page again,
the API refused it once and the live server closed it again, and the limit
banner was hidden for about ten seconds in between. Now:

- the member information is reloaded behind the open screen, which stays as
  it was. The spinner shows only while a workspace's member information loads
  for the first time;
- after a limit close, nothing reconnects the page to the live server until
  it is reloaded or another page is opened, and the limit banner stays;
- a Ctrl+S (Cmd+S on macOS) save after a limit close, and the autosave it
  resumes, are no longer reset when the network comes back;
- any other close by the server, such as a lost connection, an administrator's
  close or a restart, reconnects on focus and when the network comes back, as
  before.

**A user removed from a workspace sees its no-access screen.** When the
member information of a workspace is reloaded, for example when the network
comes back, and the API answers that the user is no longer a member (an empty
membership, or a 403 or 404), the web app forgets the user's role and project
roles in that workspace and shows "Not Authorized!" in place of the open
screen. Other workspaces are untouched. In `0.9.5` the workspace stayed on
screen, with the user's project roles, until the page was reloaded. The API
refused the removed user's requests throughout, in `0.9.5` too; only the
display was wrong. Now:

- a refused request is not retried, so the no-access screen stays;
- a request that only fails (no response, a 5xx, 408 or 429) keeps what is
  shown and is retried as before;
- a draft count that arrives after the membership is gone no longer brings
  the workspace back on screen.

**picomatch and postcss are pinned per release line, and postcss moves to
8.5.35.** Every copy of picomatch 2 stays at 2.3.2, and every copy of
picomatch 4 is pinned to 4.0.7; both are at or above the releases that fix
GHSA-c2c7-rcm5-vvqj and GHSA-3v7f-55p6-f55p. postcss moves from 8.5.25 to
8.5.35, and all its users share that one copy. Every user of picomatch or
postcss now gets a version inside the range it declares. No advisory affects
`0.9.5`'s copies of either. postcss reaches the published images through
sanitize-html; picomatch reaches the `live` image, and so the all-in-one
image, only through a file-watcher library that `live` never starts. The
other copies are used only while
building. The production dependency audit in CI now runs without any
exception.

No other security or privacy behaviour changes.

## Migrations and compatibility

No migration. This release adds no database or license migration compared
with `0.9.5`, and the migrations lockfile is unchanged, so the upgrade needs no
downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.5`.

No setting changes. The API code is that of `0.9.5`, the upgrade adds nothing
to `plane.env`, and the Compose and Swarm deployment contract is that of
`0.9.5`: the services, `variables.env` and the installers' questions are
unchanged. The Compose file changes as it does in every release: its header
names `v0.9.6-rc.1`, and it pins the Hangar images to this release's digests.
The Helm chart's templates, schema, values and Secrets are those of `0.9.5`;
only its version, its image digests and its README change, so the values need
no change and the ConfigMaps stay the same. The chart README and the
Kubernetes guide now say, for logs that earlier releases wrote, to restrict
who can read them.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.5`:

- `web` carries the two fixes above. The in-app release notes name this
  release;
- `web`, `space` and `live` ship postcss 8.5.35 through sanitize-html, which
  cleans HTML there;
- Vite builds the `web`, `admin` and `space` front ends with postcss 8.5.35
  and picomatch 4.0.7;
- `live` also carries picomatch 4.0.7, for a file-watcher library it never
  starts;
- the `api` and `proxy` code is unchanged;
- the all-in-one image bundles all of these.

No operator action is needed beyond the upgrade itself. Upgrade from `0.9.5`.
This is a release candidate, so the installers do not pick it on their own,
and the `0.9.5` script refuses a newer release than its own. On Compose and
Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.6-rc.1 ./setup.sh update-script`. It downloads and
   verifies the new script and changes nothing if a check fails. It checks the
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
3. Run `HANGAR_RELEASE=v0.9.6-rc.1 ./setup.sh upgrade`, as the owner of
   `plane-app/` or as root.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `HANGAR_RELEASE=<release> ./setup.sh update-script`
   (or plain `./setup.sh update-script` for the latest stable release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you
   what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5.

Use the `v0.9.6-rc.1` all-in-one image, or on Kubernetes run `helm upgrade`
with `--version 0.9.6-rc.1`; the values need no change, and the workers need
not be stopped first. Upgrading from a release older than `0.9.5`, including
`0.9.5-rc.1`, also brings what the [`0.9.5` notes](hangar-v0.9.5.md) and the
releases before it describe; read them first. In particular, an upgrade from
`0.9.3` or earlier must check every rate setting against the first upgrade
note of `0.9.4`, and an upgrade from `0.8.0` or earlier stops the workers
before the API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe.

Product version is `v0.9.6-rc.1`, Git tag `hangar-v0.9.6-rc.1`, Helm chart
version `0.9.6-rc.1`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.6-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.6`. `0.9.5` stays the current
stable release, and the installers and the all-in-one `stable` tag keep
choosing it unless you name this release.

The known limitations of `0.9.5`, which its
[release notes](hangar-v0.9.5.md#known-limitations-and-rollback) list, still
apply, with this exception:

- after a limit close, coming back online no longer reconnects the page to
  the live server, so the page is not closed again and the limit banner is not
  hidden. That limitation is fixed.

What remains:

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
  mount your own `/app/plane.env` to set it.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.5`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.5 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.5 ./swarm.sh
upgrade`; use the `v0.9.5` all-in-one image, which the `stable` tag still
points to; on Kubernetes run `helm upgrade` with `--version 0.9.5`. The release
check in this release's script never refuses an older release, so it does not
stand in the way of a rollback. Everything created on this release stays
readable there.

Rolling back brings back the `0.9.5` web app: when the network comes back,
the open screen is replaced by a spinner and opened again, which after a
limit close reconnects the page, closes it again and hides the limit banner
for about ten seconds; and a user removed from a workspace keeps seeing it,
with their project roles, until the page is reloaded, while the API refuses
their requests. It also brings back postcss 8.5.25 and picomatch 2.3.2 for
every user of picomatch, which no advisory affects.

Rolling back further, to `0.9.4`, works as the
[`0.9.5` notes](hangar-v0.9.5.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`,
`0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported,
because they are superseded.
