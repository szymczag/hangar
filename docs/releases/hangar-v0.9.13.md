## Security and privacy

`0.9.13` is a performance release. These notes cover everything it brings
compared with `0.9.12`: large projects open faster, the web app and God Mode
send smaller files, and saving a work item no longer holds up the rest of the
workspace. It has the code of its release candidate, `0.9.13-rc.1`.

No security or privacy changes identified. The compressed files carry the same
security headers as before.

## Migrations and compatibility

Unless a note says otherwise, the figures below compare `0.9.12` with
`0.9.13-rc.1` in one test on Docker Compose, on the same data: one API process
and a project with 10,000 work items. Your figures depend on your data and
hardware.

**Lists and Gantt charts of large projects open faster.** The API used to read
every work item of the project to show one page. It now reads only that page.
In the test, the list went from 1.75 s to 0.11 s and the Gantt chart from 1.83 s
to 0.11 s.
Spreadsheets use the same request. Small projects gain little.

**The web app and God Mode load faster on a first visit.** Their JavaScript and
CSS files are now sent compressed, and browsers keep them until a release
changes them. In the test, the first visit to a work item list went from 8.3 MB
to 3.0 MB, and from 10.6 s to 5.7 s at 10 Mbit/s.

**Work item history no longer repeats the description.** Every history entry
and comment carried the full description of the work item. In the test, the
history of an item with a 50 KB description and 190 entries went from 22.2 MB
to 258 KB, and from 1.33 s to 0.09 s.

**Saving a work item no longer holds up the workspace.** An edit used to make
other edits, comments and new work items in the whole workspace wait. Edits of
different work items now run side by side; only changes such as a new parent or
type still wait for each other within a project. With one API process the gain
is small, because that process is the limit. The edit figures come from an
earlier test of preview images against `0.9.12-rc.1`: eight clients editing
without a pause went from 16 to 19 edits a second with one API process, and from
15.5 to 33 in a separate paired test with four.

Creating a work item and attaching it to a parent at the same moment no longer
deadlocks in the test: `0.9.12` had 25 deadlocks in 200 attempts, `0.9.13-rc.1`
none.

**The bundled PostgreSQL runs with JIT off.** PostgreSQL could compile the
queries of large lists and boards again on every request, which can take longer
than running them. How much this helps depends on the data. In the test, a
board grouped by assignee went from 1.37 s to 1.20 s, and a board grouped by
state stayed at about 0.5 s.

Read these notes before you upgrade from `0.9.12`:

1. **An external PostgreSQL needs one command.** Run
   `ALTER ROLE <role> SET jit = off;` as the role Hangar connects with. It needs
   no superuser rights and applies to new connections only, so restart Hangar
   and any connection pooler afterwards. Do not put the option in
   `DATABASE_URL` behind PgBouncer, which then refuses every connection. See
   the [Compose guide](../../deployments/cli/community/README.md) ("Database JIT
   compilation"), the
   [all-in-one guide](../../deployments/aio/community/README.md) (the
   `DATABASE_URL` entry) or
   [PostgreSQL JIT compilation](../kubernetes/README.md#postgresql-jit-compilation)
   for Kubernetes.
2. **The bundled PostgreSQL restarts once.** The new option applies to the
   existing volume and changes no data. On Kubernetes this concerns the
   evaluation profile: the API has no database until the Pod is ready. If your
   values set `evaluation-postgresql.args`, add `-c` and `jit=off` to them,
   because Helm replaces the whole list.
3. **Your own proxy or CDN must keep three headers.** Pass `Content-Encoding`,
   `Vary` and `Cache-Control` on unchanged. The bundled proxy does. A build
   file that does not exist now gets 404 instead of the start page.
4. **The internal API sends less.** In the internal API (`/api/`, which the web
   app uses), `issue_detail` no longer contains `description_html` and
   `description_json` in work item history, comments and activity, including
   the comments of published boards. Read the description from the work item
   itself. The public API (`/api/v1/`) and webhooks are unchanged.
5. **Edits while the message broker is down.** If RabbitMQ is unreachable, an
   edit is now stored although the client gets a 500. Its history entry, its
   description version, its notifications and its webhooks are lost. Before,
   the edit was not stored. Creating a work item already behaves this way. Opening
   a work item also answers with an error while RabbitMQ is down; that is not
   new.

No migration. This release adds no database, `ext` or license migration
compared with `0.9.12`, and the migrations lockfile is unchanged. It adds no
background task and changes no task's arguments, so the workers need not be
stopped before the API, and the queue need not be drained before a rollback to
`0.9.12`.

No setting changes. The upgrade adds nothing to `plane.env`, and the services,
`variables.env` and the installers' questions are those of `0.9.12`. In the
Compose file, which Swarm uses too, the `plane-db` command gains `-c 'jit=off'`;
as in every release, the header names `v0.9.13` and the Hangar images are
pinned to this release's digests. In the Helm chart, the default of
`evaluation-postgresql.args` gains the same option; the templates, the schema,
the other values and the Secrets are those of `0.9.12`, and the ConfigMaps stay
the same. No translation is added or changed.

`GUNICORN_WORKERS` sets the number of API processes: `1` by default on Compose,
Swarm and the all-in-one image, and `2` on Kubernetes (`api.gunicornWorkers`).
More processes let more edits run side by side, but each one needs its own
memory and database connections; see
[API worker processes](../../deployments/cli/community/README.md#api-worker-processes).
This release does not change the defaults.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.12`:

- `api` carries the list, history and edit changes (the Celery workers, the
  scheduler and the migrator run the `api` image, and the background tasks are
  unchanged);
- `web` and `admin` carry the compressed files and the cache headers, and the
  in-app release notes in `web` name this release;
- the `space`, `live` and `proxy` code is unchanged;
- the all-in-one image bundles all of these, with the same rules for files in
  its own proxy configuration.

Upgrade from `0.9.12` or `0.9.13-rc.1`. The upgrade runs no migration. It
changes the images, the version and, coming from `0.9.12`, the JIT option of the
bundled PostgreSQL. The installers pick `0.9.13` on their own as the latest
stable release, but the `0.9.12` script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.13`, verifies it and changes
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
   `0.9.13`, the latest stable release.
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

Use the `v0.9.13` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.13`; the values need no
change unless they set `evaluation-postgresql.args`, and the workers need not be
stopped first. Upgrading from a release older than `0.9.12`, including
`0.9.12-rc.1`, also brings what the [`0.9.12` notes](hangar-v0.9.12.md) and the
releases before it describe; read them first. In particular, `0.9.10` adds the
`ext.0040` and `ext.0041` migrations, requires an active-trainer assignee on
every Workshop, withdraws the future calendar invitations of archived and
deleted Workshops and describes the direct upgrade from `0.1.0`, with
`HANGAR_ROTATE_SECRET_KEY=1` when `SECRET_KEY` is a template value.

Product version is `v0.9.13`, Git tag `hangar-v0.9.13`, Helm chart version
`0.9.13`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.13`.

## Known limitations and rollback

**Tested on the release candidate.** `0.9.13-rc.1`, which has this release's
code, passed the stack test on Compose, and no regression against `0.9.12` was
found. The release assets matched `SHA256SUMS`, Cosign verified the signature
against the tag workflow, and the images matched the published digests. With
`setup.sh`, the upgrade from `0.9.12`, the rollback to `0.9.12` and a second
upgrade all worked. None of them ran a migration, and each took about one minute
from stop to ready. The content of all 163 database tables was the same before
and after, apart from bookkeeping tables, and `plane.env` changed only in
`APP_RELEASE`. Data created on the candidate could be read and edited on
`0.9.12`. A backup was restored in separate containers and matched its source.
The regression scripts gave the same results on both versions: 163 checks
passed, and the same 5 failed on both; those checks were written for older
releases. The database indexes and tables passed amcheck, and the API answered
with a 5xx only while RabbitMQ was stopped on purpose.

Not tested: Swarm, the all-in-one image, HTTPS with HTTP/2, an external
PostgreSQL with the `ALTER ROLE` command, your own proxy or CDN, real mail,
Google Calendar, the `restore.sh` script, and more than one API process with the
published images. Kubernetes was covered only by the Helm end-to-end test.

Known behaviour in this release:

- With one API process, many edits at the same time still slow down other
  requests: in the earlier test with eight clients editing without a pause, a
  comment in another project took 0.44 s instead of 0.12 s on `0.9.12-rc.1`. In
  the separate test with four processes it also got slower, but less: 0.21 s
  instead of 0.11 s.
- During a rolling update on Kubernetes, old and new API processes can still
  deadlock under heavy load, so an occasional edit may fail and has to be
  repeated, about as often as on `0.9.12`. This ends when the last old process
  stops.
- A tab left open across the upgrade may reload once when you open a page. The
  click then has to be repeated.
- The separate epics endpoint (`/epics/<id>/`) takes no lock, as before, so of
  two edits of one Epic at the same moment one can be lost.

The known behaviour of the Workshop Planner that the
[`0.9.12` notes](hangar-v0.9.12.md#known-limitations-and-rollback) describe is
unchanged. The known limitations of `0.9.9`, which the `0.9.10`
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

**Rolling back to `0.9.12`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values. On Compose run
`HANGAR_RELEASE=v0.9.12 ./setup.sh upgrade` and then `./setup.sh start`; on
Swarm run `HANGAR_RELEASE=v0.9.12 ./swarm.sh upgrade`; name the `v0.9.12`
all-in-one image, because the `stable` tag now points to `0.9.13`; on Kubernetes
run `helm upgrade` with `--version 0.9.12`. The release check in this release's
script never refuses an older release, so it does not stand in the way of a
rollback. A rollback changes no data. It brings back the slower lists and
history, the uncompressed files and the workspace-wide wait on edits, and the
bundled PostgreSQL restarts with JIT on. `ALTER ROLE ... SET jit = off` on an
external database stays in place and does no harm on `0.9.12`.

Rolling back further, to `0.9.11`, works as the [`0.9.12`
notes](hangar-v0.9.12.md#known-limitations-and-rollback) describe. Rolling back
to `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`,
`0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`,
`0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`,
`0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are superseded.
