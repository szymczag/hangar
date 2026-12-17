## Security and privacy

`0.9.5` is a maintenance release. These notes cover everything it brings
compared with `0.9.4`: updated build dependencies and a fix to the page
editor's save after a limit close. This is its first release candidate.

**Vite and semver are updated to releases that fix two advisories.** Vite
moves from 8.2.4 to 8.2.6, which fixes GHSA-p4f5-76q4-ffq7; its bundler
Rolldown moves with it from 1.2.16 to 1.2.19. Every copy of semver is pinned to a fixed release of its
line, 5.7.3, 6.3.2 or 7.8.6, which fixes GHSA-rfgr-cjwv-66j6. Neither issue
affects a running Hangar deployment, `0.9.4` included:

- the Vite advisory concerns only a Vite development server that is reachable
  from the network. Vite only builds the `web`, `admin` and `space` front ends.
  The published images, the all-in-one image, the Compose and Swarm
  deployments and the Helm chart serve the built files with nginx or
  `react-router-serve` and never start a Vite server;
- the semver advisory concerns version ranges taken from untrusted input. The
  only semver in a published image is the one the image library sharp uses in
  `live`, and so in the all-in-one image, to check its own Node.js and libvips
  versions; no user input reaches it. The other copies are used only while
  building;
- `pnpm dev` starts the development servers on 127.0.0.1 only, so a
  contributor's default setup was not exposed either. Anyone who started a
  development server with `--host`, or made its port reachable from other
  machines in another way, should update their checkout.

**After a limit close, the page editor waits for Ctrl+S to save.** When the
live server closes a page as too large (`document_too_large`) or nested too
deeply (`document_too_deep`), the browser keeps the editor's content and no
longer sends it to the API on its own. In `0.9.4` the fallback save made one automatic
attempt after such a close, which the API refused, and only that refusal
showed the limit banner. Now:

- the fallback save makes no automatic attempt after a limit close, and the
  limit banner shows when the server closes the page;
- Ctrl+S (Cmd+S on macOS) makes one save attempt, so a page whose content was
  reduced can be saved. Once that save succeeds, the limit banner clears and
  the notice "Changes are being saved. Reload the page to resume live
  collaboration." takes its place. The autosave then runs every 30 seconds
  until the API refuses the page again. The notice shows while that autosave
  runs, unless a warning that changes are not being saved takes its place; it
  clears if the page becomes read-only;
- live collaboration on that page stays off in that tab until the page is
  reloaded, so the header keeps showing "Connection lost" while the page is
  saved over HTTP. Reloading the page resumes live collaboration. When the
  network comes back, the browser reconnects briefly, as the known
  limitations below describe;
- any other close by the server, such as an administrator's or a restart,
  reconnects as before, and the rest of the fallback save behaves as in
  `0.9.4`.

No other security or privacy behaviour changes.

## Migrations and compatibility

No migration. This release adds no database or license migration compared
with `0.9.4`, and the migrations lockfile is unchanged, so the upgrade needs no
downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.4`.

No setting changes. The API code is that of `0.9.4`, the upgrade adds nothing
to `plane.env`, and the Compose and Swarm deployment contract is that of
`0.9.4`: the services, `variables.env` and the installers' questions are
unchanged. The Compose file changes as it does in every release: its header
names `v0.9.5-rc.1`, and it pins the Hangar images to this release's digests.
The Helm chart's templates, schema, values and Secrets are those of `0.9.4`;
only its version and image digests change, so the values need no change and
the ConfigMaps stay the same.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.4`:

- `web` carries the editor fix above, with the shared editor package's
  collaboration hook that it bundles. The in-app release notes name this
  release;
- `web`, `admin` and `space` are built with Vite 8.2.6;
- `live` carries semver 7.8.6 for sharp;
- the `api` and `proxy` code is unchanged, and `space`, `admin` and `live`
  do not use the editor package's changed hook;
- the all-in-one image bundles all of these.

No operator action is needed beyond the upgrade itself. Upgrade from `0.9.4`.
This is a release candidate, so the installers do not pick it on their own,
and the `0.9.4` script refuses a newer release than its own. On Compose and
Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.5-rc.1 ./setup.sh update-script`. It downloads and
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
3. Run `HANGAR_RELEASE=v0.9.5-rc.1 ./setup.sh upgrade`, as the owner of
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

Use the `v0.9.5-rc.1` all-in-one image, or on Kubernetes run `helm upgrade`
with `--version 0.9.5-rc.1`; the values need no change, and the workers need
not be stopped first. Upgrading from a release older than `0.9.4`, including
`0.9.4-rc.1` and `0.9.4-rc.2`, also brings what the
[`0.9.4` notes](hangar-v0.9.4.md) and the releases before it describe; read
them first. In particular, an upgrade from `0.9.3` or earlier must check every
rate setting against the first upgrade note of `0.9.4`, and an upgrade from
`0.8.0` or earlier stops the workers before the API, as the
[`0.9.0` notes](hangar-v0.9.0.md) describe.

Product version is `v0.9.5-rc.1`, Git tag `hangar-v0.9.5-rc.1`, Helm chart
version `0.9.5-rc.1`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.5-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.5`. `0.9.4` stays the current
stable release, and the installers and the all-in-one `stable` tag keep
choosing it unless you name this release.

The known limitations of `0.9.4`, which its
[release notes](hangar-v0.9.4.md#known-limitations-and-rollback) list, still
apply, with this exception:

- after a limit close, the limit banner shows when the server closes the page,
  the fallback save makes no automatic attempt that the API refuses, and once
  Ctrl+S has saved the reduced page the notice "Changes are being saved.
  Reload the page to resume live collaboration." tells the editor that saving
  works again.

What remains:

- After the live server closes a page as too large or nested too deeply, live
  collaboration on that page stays off in that tab until it is reloaded, even
  once Ctrl+S has saved the reduced page. Until then other editors' changes
  do not appear and the header shows "Connection lost"; nothing is saved on
  its own until Ctrl+S has saved the reduced page, and from then on changes
  are saved over HTTP every 30 seconds. Reloading the page resumes live collaboration.
- After a limit close, the browser still reconnects to the live server when
  the network comes back (its `online` event). The live server then stores
  the page again, the API refuses it once, and the live server closes the page
  again; the limit banner is hidden for about ten seconds in between. The
  browser sends no save request, nothing repeats until the network comes back
  again, and nothing restarts. Focus and switching back to the tab do not
  reconnect.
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

**Rolling back to `0.9.4`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.4 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.4 ./swarm.sh
upgrade`; use the `v0.9.4` all-in-one image, which the `stable` tag still
points to; on Kubernetes run `helm upgrade` with `--version 0.9.4`. The release
check in this release's script never refuses an older release, so it does not
stand in the way of a rollback. Everything created on this release stays
readable there.

Rolling back brings back the `0.9.4` page editor after a limit close: one
automatic save attempt that the API refuses before the limit banner shows,
and a reconnect after such a close, when the tab regains focus or the network
comes back, that repeats the close and another refused attempt, hiding the banner
for about ten seconds each time; and no notice that saving works again after Ctrl+S has saved the reduced page. It
also brings back the build-time Vite and semver releases, which do not affect
a running deployment.

Rolling back further, to `0.9.3`, works as the
[`0.9.4` notes](hangar-v0.9.4.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`,
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
