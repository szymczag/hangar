## Security and privacy

`0.9.14` makes the API faster and lets you send workspace invitations again.
These notes cover everything it brings compared with `0.9.13`. It has the code
of its release candidate, `0.9.14-rc.1`.

**Project invitations check the workspace membership.** If an account already
has a membership of the workspace on record, it must be active to join a project
there. Otherwise Hangar answers 403 and the invitation stays unused. Returning to
a workspace takes an invitation to the workspace.

The public view of a workspace invitation no longer returns `message`. The web
app does not read it.

## Migrations and compatibility

The figures below compare the code of `0.9.13` with the code of this release on
one Docker Compose installation: synthetic data, a project of 10,001 work items
and one machine shared with other work. They come from two tests:

- **the candidate test**, on the published `0.9.14-rc.1` images with one API
  process;
- **the earlier test**, on preview images with the same API code. All figures
  with two API processes come from it, and so do the figures for `0.9.13` on
  connections, memory and database restarts.

They are measurements, not a promise: yours depend on your data and hardware.

**The API answers faster and limits its database connections.** Every request
used to open its own PostgreSQL connection. Each API process now keeps up to 20
and reuses them. In the candidate test, a light request went from 18.5 to 6.7 ms
and a list of 100 work items from 104 to 77 ms. With 80 clients at once, the API
used 20 connections instead of 80. In the earlier test, opening a work item went
from 65 to 38 ms, and two processes used 40 connections instead of 79.

**New installations run two API processes.** This applies to Compose, Swarm and
the all-in-one image; Kubernetes already had two. One busy person then holds up
others less. In the earlier test, eight clients reading at once got 40 answers a
second from one process before the change, 47 from one after it and 84 from two.
A comment written while eight others edited without a pause took 0.43 s, 0.39 s
and 0.20 s. Existing Compose and Swarm installations stay at one, and there eight
clients editing without a pause gain little: 22.3 edits a second instead of 21.5
in the candidate test. See note 1.

**Replacing an API process no longer interrupts requests.** The API replaces
its processes from time to time, now after 10,000 to 12,000 requests instead of
1,200 to 2,200. In the earlier test, with frequent replacements under load, one
process lost 2 or 3 requests a minute (502) before and none now. The slowest
request went from 3.4 s to 1.7 s with one process, and took 0.6 s with two.

**Workspace invitations can be sent again.** The members page now shows whether
an invitation is pending, expired or declined, and when it expires. Whoever may
manage an invitation can resend it while it is pending or expired, once a minute
per invitation and up to 60 times an hour per person. The new link is valid for
seven days and the earlier one stops working. For a declined one, send a new
invitation. In addition:

- Inviting an address whose invitation expired or was declined now sends a new
  one. Before, Hangar reported success and sent nothing.
- If one address in a request is refused, nobody is invited, and the message
  says why.
- The invitation page says when an invitation has expired or is for another
  address, and takes people who are already members to the workspace.
- Accepting an invitation no longer changes the role of an active member.

Read these notes before you upgrade from `0.9.13`:

1. **Compose and Swarm keep one API process.** The upgrade keeps your
   `GUNICORN_WORKERS` in `plane.env`, `1` unless you changed it. Single requests
   get faster, but most of the gain for people working at the same time needs a
   second process: set `GUNICORN_WORKERS=2` in `plane.env` and run
   `./setup.sh restart` (Swarm: `./swarm.sh redeploy`). The API used up to about
   200 MB before (earlier test) and about 270 MB with one process now (both
   tests), and 358 MB with two (earlier test), so the second takes about 90 MB.
   The all-in-one image moves to two by itself, unless you mount your own
   `/app/plane.env`.
2. **Check the connection limit of your own PostgreSQL.** The API opens at most
   20 connections per process: 40 with two, and up to 80 during a Kubernetes
   upgrade, when the old and the new Pod run side by side. During the upgrade
   from `0.9.13` itself, the old Pod still opens a connection for every request,
   without a limit, so upgrade at a quiet time. A read replica gets as many
   again. Leave room for the background workers, which do not use the
   pool. On the Kubernetes evaluation profile, set `api.databasePoolSize` to
   `10` on nodes with more than 16 CPU cores.
3. **The pool can be changed or switched off.** `API_DATABASE_POOL_SIZE` (chart:
   `api.databasePoolSize`) sets the connections per process. To switch the pool
   off, set it to `0`: every request then opens a new connection again, without a
   limit. On Compose and Swarm, change it in `plane.env`, then run
   `./setup.sh restart` or `./swarm.sh redeploy`. The all-in-one image ignores it
   when passed with `-e`: mount your own `/app/plane.env`. On Kubernetes, change
   the value with `helm upgrade`. Do not set it to only a few: some requests hold
   a connection while Google or the object storage answers.
4. **Requests wait while the database is away.** They used to fail at once. Now
   they usually fail after 10 s; the longest took about 20 s in the earlier test,
   and the limits add up to about 25 s. When the database is back, the API
   reconnects by itself. The exception is a failover that leaves the old
   primary running read-only: restart the API then. See
   [API database connections](../kubernetes/README.md#api-database-connections).
5. **Two waits are shorter, also with the pool off.** An AI request waits 2
   minutes for an answer instead of 10 and is tried at most twice. A storage
   call during a request waits 5 s for a connection and 30 s for an answer and
   is tried at most twice. Your object storage must finish copying the largest
   file you allow (`FILE_SIZE_LIMIT`) within 30 s. Background tasks keep the
   former storage limits.
6. **gunicorn's log lines are JSON now**, like the other API log lines. Adjust
   log filters that look for the old text.
7. **Invitations and the APIs.** An invitation created through the public API
   (`/api/v1/`) is now emailed and can be accepted, so scripts that create them
   send mail; inviting an active member is refused. Invitations created there
   before the upgrade have no expiry date, so they show as expired: resend them.
8. **Automatic joining by email domain** now uses the role from a pending
   invitation that a workspace admin sent, higher or lower than the configured
   one. For an unverified address it can only lower the role. A project role
   given this way is never higher than the workspace role. Existing memberships
   do not change. See
   [federated sign-in](../federated-sso-security.md).

No migration. This release adds no database, `ext` or license migration
compared with `0.9.13`. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue need
not be drained before a rollback to `0.9.13`.

One new setting: on Compose and Swarm the upgrade adds
`API_DATABASE_POOL_SIZE=20` to `plane.env`, and the chart gains
`api.databasePoolSize`. Apart from the new default of `GUNICORN_WORKERS`, the
other values, the Secrets and the installers' questions are those of `0.9.13`.
Four new texts on the members page are translated into all languages.

Each release builds all seven Hangar images afresh with refreshed Alpine
packages, so every image digest changes. Of the application code, `api` and
`web` change; `admin`, `space`, `live` and `proxy` do not. The all-in-one image
bundles all of them.

Upgrade from `0.9.13` or `0.9.14-rc.1`. The upgrade runs no migration. The
installers pick `0.9.14` on their own as the latest stable release, but the
`0.9.13` script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.14`, verifies it and changes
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
   `0.9.14`, the latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release)
   before `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells
   you what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5. If you
saved the Swarm script as `setup.sh`, as the install guide does, run it under
that name wherever these notes say `./swarm.sh`.

Use the `v0.9.14` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.14`; the values need no
change. Upgrading from a release older than `0.9.13`, including `0.9.13-rc.1`,
also brings what the [`0.9.13` notes](hangar-v0.9.13.md) and the releases before
it describe; read them first. From `0.9.12` or older, an external PostgreSQL needs the
`ALTER ROLE` command described there.

Product version is `v0.9.14`, Git tag `hangar-v0.9.14`, Helm chart version
`0.9.14`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.14`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.14-rc.1`, which has this
release's code, passed the stack test on Compose with one API process, and no
regression was found. The test started from `0.9.13-rc.1`, which has the code of
`0.9.13`, not from `0.9.13` itself.

- **Upgrade and rollback.** The release assets matched `SHA256SUMS`, Cosign
  verified the signature, and the images matched the published digests. With
  `setup.sh`, the upgrade, the rollback and a second upgrade all worked, without
  a migration and each in about one minute until Hangar was ready. The content of
  all 163 database tables was the same before and after, apart from bookkeeping
  tables. The upgrade changed `plane.env` only in `APP_RELEASE` and the new pool
  setting. Data created on the candidate could be read and edited after the
  rollback, and a backup was restored in separate containers.
- **Invitations.** Links opened in every state, signed in and signed out, on wide
  and narrow screens. Resending, inviting again, accepting, declining, the public
  API, joining by email domain at a password sign-in, and the project membership
  check worked as described above. Invitations sent from the candidate could be
  accepted after the rollback.
- **Pool off.** With `API_DATABASE_POOL_SIZE=0` the API worked, as fast as before
  the upgrade: 18.3 ms for a light request.
- **Regression scripts.** 163 checks passed and 5 failed. The same 5 failed in the
  tests before this release; those checks were written for older releases. The
  database indexes passed amcheck.

**Tested only on the earlier preview images**, whose API code is the same: two
API processes on Compose, a database outage of 75 seconds, and frequent
replacement of the API processes.

**On Kubernetes**, the chart and images of the candidate passed the Helm
end-to-end test on Kubernetes 1.36.

**Not tested:** Swarm, the all-in-one image, HTTPS, an external PostgreSQL,
PgBouncer, a real read replica, failover to another database server, a real mail
server, a real Google calendar, sign-in through Google, OIDC or SAML and
automatic joining through them, an AI provider or object storage that stops
answering, and memory use over many hours. On Kubernetes, nothing beyond the Helm
end-to-end test was tested.

Known behaviour in this release:

- With one API process, many edits at the same time still slow down other
  requests, as the figures above show.
- Requests that use a connection at the moment the database restarts can fail.
  With one process and eight clients, 1 and 4 did in two runs of the candidate
  test; before, 21 and 19 did.
- Somebody who opens an invitation link signed out and presses Accept or Ignore
  is sent to sign in and then back to the invitation. They have to press Accept or
  Ignore a second time.
- While RabbitMQ is down, opening or editing a work item answers with an error,
  as on `0.9.13`; the edit is stored.
- While RabbitMQ is down, inviting or resending answers with an error. The
  invitation is stored but no email is sent, and after a resend the earlier link
  no longer works. Resend it once RabbitMQ is back.
- On Kubernetes, a worker of the old release may skip the email of an invitation
  resent while `helm upgrade` runs. Resend it once the upgrade is done.
- Not new: about 30 page loads a minute from one address, or 15 of the sign-in
  page, use up a limit, and the next one shows an error page. Every full page
  load reads the instance settings, and that request counts against the limit
  for anonymous requests, 30 a minute per address, for signed-in people too. In
  the candidate test, the 31st load within a minute was refused for somebody
  signed in, and the 16th on the sign-in page. The page then says "Hangar didn't
  start correctly" for up to about a minute, although every service is running.
  Moving between pages inside the app does not count. Several people behind one
  address probably share the limit; that was not measured. See
  [#751](https://github.com/szymczag/hangar/issues/751).
- Not new: a project invitation created through the API cannot be accepted from
  its email, because the link leads to no page. The web app does not send project
  invitations: its dialog adds workspace members to a project directly. Workspace
  invitations are not affected. See
  [#752](https://github.com/szymczag/hangar/issues/752).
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

**Rolling back to `0.9.13`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values. On Compose run
`HANGAR_RELEASE=v0.9.13 ./setup.sh upgrade` and then `./setup.sh start`; on
Swarm run `HANGAR_RELEASE=v0.9.13 ./swarm.sh upgrade`; name the `v0.9.13`
all-in-one image, because the `stable` tag now points to `0.9.14`; on Kubernetes
run `helm upgrade` with `--version 0.9.13`. The release check in this release's
script never refuses an older release. A rollback changes no data. It removes
`API_DATABASE_POOL_SIZE` from `plane.env` and keeps your `GUNICORN_WORKERS`. If
you changed the pool size, set it again after the next upgrade. The rollback
brings back a new database connection for every request, without a limit, and the
earlier invitation rules. If only the pool causes trouble, you need not roll
back: switch it off as note 3 describes.

Rolling back further, to `0.9.12`, works as the
[`0.9.13` notes](hangar-v0.9.13.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.14-rc.1`, `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`,
`0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`,
`0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`,
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
