## Security and privacy

`0.9.12` is a maintenance release for the Workshop Planner. These notes cover
everything it brings compared with `0.9.11`: dates in the capacity screens and
on Workshops follow the app language, the Workshop summary in a work item's
properties no longer cuts off its dates, and two tests that failed at random
are made deterministic. This is its first release candidate.

No security or privacy changes identified. The limit of 30 Content Security
Policy reports a minute is unchanged: only its tests change, so that a burst of
reports no longer straddles a minute boundary by chance.

## Migrations and compatibility

**Capacity dates follow the app language.** The capacity screens (the trainer
ledger, its day tabs, the week and month steppers, the Workshop Planner and its
plan toolbar, training links, reports and imports) formatted dates and times
in the browser's language. They now use the language picked in Hangar, so a
person who chose Polish reads Polish month and day names whatever their
browser says. Ukrainian, which the app stores as `ua`, formats as `uk`.
English reads as before.

**Workshop dates follow the app language.** The sessions widget of a Workshop
work item, which shows when each session blocks trainer time, and the date
range in the work item's Workshop property also use the language picked in
Hangar.

**The Workshop summary in the work item properties wraps.** At 1440 pixels the
Workshop row cut its summary to "3 sessions · Jan 1…", hiding the end date. It
now wraps after the "·" and keeps the date range on one line.

Two tests that failed at random are fixed. The Workshop creation dialog
test that chose a template now runs as two shorter tests, and the Content
Security Policy report limit tests pin the clock. The capacity trainer ledger
is split into smaller components with no change in behaviour.

No migration. This release adds no database, `ext` or license migration
compared with `0.9.11`, and the migrations lockfile is unchanged, so the
upgrade needs no downtime for the schema. It adds no background task and
changes no task's arguments, so the workers need not be stopped before the
API, and the queue need not be drained before a rollback to `0.9.11`.

No setting changes. The upgrade adds nothing to `plane.env`, and the Compose
and Swarm deployment contract is that of `0.9.11`: the services,
`variables.env` and the installers' questions are unchanged. The Compose file
changes as it does in every release: its header names `v0.9.12-rc.1`, and it
pins the Hangar images to this release's digests. The Helm chart's templates,
schema, values and Secrets are those of `0.9.11`; only its version, its image
digests and its README change, so the values need no change and the
ConfigMaps stay the same. No translation is added or changed.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.11`:

- `web` carries every change above, and its in-app release notes name this
  release;
- the `api` code is unchanged apart from its tests (the Celery workers, the
  scheduler and the migrator run the `api` image), and the API behaves as in
  `0.9.11`;
- the `space`, `admin`, `live` and `proxy` code is unchanged;
- the all-in-one image bundles all of these.

Upgrade from `0.9.11`. This is a release candidate, so the installers do not
pick it on their own, and the `0.9.11` script refuses a newer release than its
own. On Compose and Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.12-rc.1 ./setup.sh update-script`. It downloads and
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
3. Run `HANGAR_RELEASE=v0.9.12-rc.1 ./setup.sh upgrade`, as the owner of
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

Use the `v0.9.12-rc.1` all-in-one image, or on Kubernetes run `helm upgrade`
with `--version 0.9.12-rc.1`; the values need no change, and the workers need
not be stopped first. Upgrading from a release older than `0.9.11`, including
`0.9.11-rc.1`, also brings what the [`0.9.11` notes](hangar-v0.9.11.md) and
the releases before it describe; read them first. In particular, `0.9.10`
adds the `ext.0040` and `ext.0041` migrations, requires an active-trainer
assignee on every Workshop, withdraws the future calendar invitations of
archived and deleted Workshops and describes the direct upgrade from `0.1.0`,
with `HANGAR_ROTATE_SECRET_KEY=1` when `SECRET_KEY` is a template value.

Product version is `v0.9.12-rc.1`, Git tag `hangar-v0.9.12-rc.1`, Helm chart
version `0.9.12-rc.1`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.12-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.12`. `0.9.11` stays the current
stable release, and the installers and the all-in-one `stable` tag keep
choosing it unless you name this release.

The stack test runs on this published candidate, and its result goes into the
`0.9.12` notes.

Known behaviour of the Workshop Planner in this release:

- Choosing a checklist template other than the default when creating a
  Workshop adds it on top of the workspace's default checklist; it does not
  replace it.
- Durations keep the "2h 30m" units in every language; only dates and times
  follow the app language.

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

**Rolling back to `0.9.11`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.11 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.11 ./swarm.sh
upgrade`; use the `v0.9.11` all-in-one image, which the `stable` tag still
points to; on Kubernetes run `helm upgrade` with `--version 0.9.11`. The
release check in this release's script never refuses an older release, so it
does not stand in the way of a rollback. A rollback changes no data. It brings
back dates in the browser's language on the capacity screens and on
Workshops, and the Workshop summary that cuts off its dates at 1440 pixels.

Rolling back further, to `0.9.10`, works as the
[`0.9.11` notes](hangar-v0.9.11.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`,
`0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`,
`0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or
`0.9.0-rc.2` is not supported, because they are superseded.
