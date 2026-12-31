# Hangar Helm chart

This directory contains the Hangar-owned Helm chart for Kubernetes. The chart is
published as an OCI artifact at:

```text
oci://ghcr.io/szymczag/charts/hangar
```

The latest stable chart is `0.9.23` (`appVersion: v0.9.23`). The release
candidate `0.9.23-rc.1` is superseded by it, and so are the
release candidates `0.9.21-rc.1`, `0.9.20-rc.1`, `0.9.19-rc.1`, `0.9.18-rc.1`, `0.9.18-rc.2`, `0.9.17-rc.1`, `0.9.17-rc.2`, `0.9.16-rc.1`, `0.9.15-rc.1`, `0.9.14-rc.1`, `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.1`, `0.9.6-rc.2`, `0.9.5-rc.1`, `0.9.4-rc.1`, `0.9.4-rc.2`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1`, `0.9.0-rc.2`, `0.8.0-rc.1`,
`0.7.0-rc.1`, `0.7.0-rc.2`, `0.6.0-rc.2`, `0.5.0-rc.1`, `0.4.0-rc.1`,
`0.4.0-rc.2`, `0.4.0-rc.3`, `0.4.0-rc.4`, `0.3.0-rc.1`, `0.3.0-rc.2`,
`0.2.0-rc.1`, `0.2.0-rc.2` and `0.2.0-rc.3`; do
not install those, and upgrade an installation on any of them to `0.9.23`.
There are no charts `0.9.21` and `0.9.22`: their publication stopped before the chart was
pushed because the registry refused the `live` image, so do not deploy their images. There is
no chart `0.6.0-rc.1`: that publication stopped before the chart was
pushed because its `live` image does not start, so do not deploy its images. The chart's evaluation profile is live-qualified on AMD64. The
chart is qualified for evaluation only and is not yet supported for production. Release packaging stages these versions and immutable
image digests from the release tag; source defaults remain fail-closed.

## Start here

- [Kubernetes documentation](../../docs/kubernetes/README.md)
- [Evaluation installation tutorial](../../docs/kubernetes/evaluation-install.md)
- [Production-profile qualification guide](../../docs/kubernetes/production-install.md)
- [Configuration reference](../../docs/kubernetes/configuration.md)
- [Operations](../../docs/kubernetes/operations.md)
- [Security and artifact verification](../../docs/kubernetes/security.md)
- [Troubleshooting](../../docs/kubernetes/troubleshooting.md)
- [Secure email and OpenPGP operations](../../docs/aws-ses-email-operations.md)

Google Calendar trainer capacity remains disabled unless
`googleCalendarCapacity.enabled=true`. Before enabling it, add the dedicated
Fernet keyring named by `existingSecrets.application.calendarTokenEncryptionKeysKey`
and register the public `/auth/google/calendar/callback/` URI. The API fails
closed when encryption is not configured; see the configuration reference.
Capacity queries are capped at 25 trainers and 14 days. The chart defaults to
atomic Valkey-backed limits of 20 requests/minute per user and 60/minute per
workspace; tune them through `googleCalendarCapacity.limits`.

Inspect the published chart without registry credentials:

```bash
helm show chart oci://ghcr.io/szymczag/charts/hangar \
  --version 0.9.23
```

Do not use `0.1.0-rc.1`, `0.1.0-rc.2`, `0.1.0-rc.20`, `0.1.0-rc.24`,
`0.1.0-rc.25`, `0.1.0-rc.28`, `0.1.0-rc.33`, or `0.1.0-rc.59`; those versions were
consumed by incomplete publication attempts. Releases `rc.31` through `rc.38` are
retired after a repository-history privacy correction and are not supported
installation, upgrade, or rollback targets. `rc.64` through `rc.67` are not upgrade
targets for a deployment that holds a Workshop: their migration `ext.0037` fails
there, so upgrade to `rc.68` or later instead. `rc.62` is not a usable target for
any deployment with Google Calendar capacity enabled. Earlier `rc.12` through
`rc.17` additionally contain frontend migration failures.

Use `0.9.23`. Compared with `0.9.20`, it adds no migration and no background task, and its
values, Secrets and templates are those of `0.9.20`. A press in the menus and calendars of a
work item opened beside a list no longer closes it, so dates chosen there are saved. Escape
keeps the work item dialog open, and on phones messages appear at the top of the screen. The
Live and Space images carry a newer `ws` library with four security fixes. Upgrade from
`0.9.20`, `0.9.21-rc.1` or `0.9.23-rc.1` with `helm upgrade` and `--version 0.9.23` without
stopping the workers and without changing the values. From a release older than `0.9.20`,
`db.0137` runs during this upgrade, as described below for `0.9.20`. Compared with
`0.9.23-rc.1`, only the release notes, the in-app release notes and the guides change. The
[release notes](../../docs/releases/hangar-v0.9.23.md) list every change. `0.9.20` is the
previous stable release and the supported rollback target; rolling back from `0.9.23` to it
needs no schema change, no queue drain and no change to the values: run `helm upgrade` with
`--version 0.9.20`. The release candidates are not rollback targets.

`0.9.20` compared with `0.9.19` adds one migration, `db.0137`, which the migration Job
runs during the upgrade; back up PostgreSQL first, and let the backup finish before you upgrade,
because a running `pg_dump` holds the migration up. It adds no background task, and its values,
Secrets and templates are those of `0.9.19`. A repeated **Save** after a lost answer creates no
second work item, and work items of archived cycles and modules have a column of their own. The
edit dialog stays open when its work item leaves the list. Upgrade from `0.9.19` or
`0.9.20-rc.1` with `helm upgrade` and `--version 0.9.20` without stopping the workers and
without changing the values. Compared with `0.9.20-rc.1`, only the release notes, the in-app
release notes and the guides change. The
[release notes](../../docs/releases/hangar-v0.9.20.md) list every change. `0.9.19` is the
stable release before it and a supported rollback target; rolling back from `0.9.20` to it
needs no schema change, no queue drain and no change to the values, because `0.9.19` runs on the
migrated database: run `helm upgrade` with `--version 0.9.19` and leave the migration applied. A
rollback to a release older than `0.9.19` is not tested on the migrated database. The release
candidate is not a rollback target.

`0.9.19` compared with `0.9.18` adds no migration and no background task, and its
values, Secrets and templates are those of `0.9.18`. Work items whose last label, assignee or
module was removed stay in lists grouped by it, the total of a grouped list counts each work
item once, and project and published boards load faster. Upgrade from `0.9.18` or
`0.9.19-rc.1` with `helm upgrade` and `--version 0.9.19` without stopping the workers and
without changing the values. Compared with `0.9.19-rc.1`, only the release notes, the in-app
release notes and the guides change. The
[release notes](../../docs/releases/hangar-v0.9.19.md) list every change. `0.9.18` is the
stable release before it and a supported rollback target; rolling back from `0.9.19` to it
needs no schema change, no queue drain and no change to the values: run `helm upgrade` with
`--version 0.9.18`. The release candidate is not a rollback target.

`0.9.18` compared with `0.9.17` adds no migration, and its values, Secrets and
templates are those of `0.9.17`. It copies a work item together with its sub-work items,
lets people choose a Workshop's checklist and tells them about its tasks, and keeps sign-in
codes when the API restarts. It adds one background task,
`plane.ext.tasks.notify_checklist_people`; a worker of `0.9.17` discards it, so a
notification can be lost while old workers still run. For `ISSUE_COPY_RATE_LIMIT` the
default of `30/hour` applies; it cannot be changed through the chart in this release.
Upgrade from `0.9.17`, `0.9.18-rc.1` or `0.9.18-rc.2` with `helm upgrade` and `--version
0.9.18` without changing the values. Coming from `0.9.17`, do not change settings in God
Mode meanwhile. Compared with `0.9.18-rc.2`, only the release notes, the in-app release
notes and the guides change. The [release notes](../../docs/releases/hangar-v0.9.18.md)
list every change. `0.9.17` is the stable release before it and a supported rollback
target; rolling back from `0.9.18` to it needs no schema change, no queue drain and no
change to the values: run `helm upgrade` with `--version 0.9.17`. The release notes say
what then happens to codes and to the due dates of checklist tasks. The release candidates
are not rollback targets.

`0.9.17` compared with `0.9.16` adds no migration and no background task, and its
values, Secrets and templates are those of `0.9.16`. It tries email again when the mail
server is unreachable, its workers log why a task failed or why they stopped, and its pages
load the editor and the charts only when they need them. Upgrade from `0.9.16`,
`0.9.17-rc.1` or `0.9.17-rc.2` with `helm upgrade` and `--version 0.9.17` without stopping
the workers and without changing the values. Compared with `0.9.17-rc.2`, only the release
notes, the in-app release notes and the guides change. The
[release notes](../../docs/releases/hangar-v0.9.17.md) list every change. `0.9.16` is the
stable release before it and a supported rollback target; rolling back from `0.9.17` to it
needs no schema change, no queue drain and no change to the values: run `helm upgrade` with
`--version 0.9.16`. Email that then waits for another attempt may not be sent; the release
notes say how to avoid that. The release candidates are not rollback targets.

`0.9.16` compared with `0.9.15` adds no migration and no background task,
and its Secrets are those of `0.9.15`. It adds the Deployment `external-worker` for
webhooks, exports and other slow tasks, with the values `externalWorker.*`, and limits
the worker processes with `worker.concurrency` and `mail.worker.concurrency`; see
[Background worker processes](#background-worker-processes). Upgrade from `0.9.15` or
`0.9.16-rc.1` with `helm upgrade` and `--version 0.9.16` without stopping the workers.
Do not use `--reuse-values` from `0.9.15`, which leaves the new worker out, and add
`external-worker` to network rules of your own that name `worker`. Compared with
`0.9.16-rc.1`, only the release notes, the in-app release notes and the guides change.
The [release notes](../../docs/releases/hangar-v0.9.16.md) list every change. `0.9.15`
is the stable release before it and a supported rollback target; rolling back from
`0.9.16` to it needs no schema change and no queue drain: run `helm upgrade` with
`--version 0.9.15`. That chart refuses `mail.worker.concurrency`, so remove it from your
values file first and do not use `--reuse-values`, which carries it over. Slow tasks
that still wait then run six hours after they were queued. `0.9.16-rc.1` is not a
rollback target.

`0.9.15` compared with `0.9.14` adds no migration and no background task,
and its Secrets are those of `0.9.14`. Two values are new:
`application.anonRateLimit` (default `30/minute`) and
`application.instanceRateLimit` (default `300/minute`), which the API ConfigMap
gets as `ANON_RATE_LIMIT` and `INSTANCE_RATE_LIMIT`; see [Limits per client
address](#limits-per-client-address). Upgrade from `0.9.14` or `0.9.15-rc.1` with
`helm upgrade` and `--version 0.9.15` without stopping the workers and without
changing the values. Compared with `0.9.15-rc.1`, only the release notes and the
in-app release notes change. The [release
notes](../../docs/releases/hangar-v0.9.15.md) list every change. `0.9.14` is the
stable release before it and a supported rollback target; rolling back from
`0.9.15` to it needs no schema change and no queue drain: run `helm upgrade` with
`--version 0.9.14`. That chart refuses the two new values, so remove them from
your values file first and do not use `--reuse-values`, which carries them over.
`0.9.15-rc.1` is not a rollback target.

`0.9.14` compared with `0.9.13` adds no migration and no background
task, and its Secrets are those of `0.9.13`. One value is new:
`api.databasePoolSize` (default `20`) limits the database connections that each
API worker keeps open and reuses, and the API Deployment gets it as
`API_DATABASE_POOL_SIZE`. Upgrade from `0.9.13` or `0.9.14-rc.1` with `helm
upgrade` and `--version 0.9.14` without stopping the workers and without changing
the values. Compared with `0.9.14-rc.1`, only the release notes and the in-app
release notes change. First check that your PostgreSQL allows the API 80
connections, which it can reach during an upgrade, or lower the value; see
[API database connections](#api-database-connections). During the upgrade from
`0.9.13` itself, the old Pod still opens a connection for every request, without
a limit, so upgrade at a quiet time. The
[release notes](../../docs/releases/hangar-v0.9.14.md) list every change.
`0.9.13` is the stable release before it and a supported rollback target;
rolling back from `0.9.14` to it needs no schema change, no queue drain and no
change to the values: run `helm upgrade` with `--version 0.9.13`, which ignores
`api.databasePoolSize`. `0.9.14-rc.1` is not a rollback target.

`0.9.13` compared with `0.9.12` adds no migration and no background
task, and its templates, schema and Secrets are those of `0.9.12`. One default
value changes: `evaluation-postgresql.args` gains `-c jit=off`, so the
evaluation PostgreSQL Pod restarts once, and the API has no database until it is
ready. Upgrade from `0.9.12` or `0.9.13-rc.1` with `helm upgrade` and `--version
0.9.13` without stopping the workers. Compared with `0.9.13-rc.1`, only the
release notes and the in-app release notes change. Change the values only if
they set `evaluation-postgresql.args`: add `-c` and `jit=off` there. For an
external database, see [PostgreSQL JIT
compilation](../../docs/kubernetes/README.md#postgresql-jit-compilation). A
proxy or CDN in front of the cluster must pass `Content-Encoding`, `Vary` and
`Cache-Control` on unchanged. The [release
notes](../../docs/releases/hangar-v0.9.13.md) list every change. `0.9.12` is the
stable release before it and a supported rollback target; rolling back from
`0.9.13` to it needs no schema change, no queue drain and no change to the
values: run `helm upgrade` with `--version 0.9.12`; the evaluation PostgreSQL
restarts once more, with JIT on. `0.9.13-rc.1` is not a rollback target.

`0.9.12` compared with `0.9.11` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.11`, so
upgrade to it from `0.9.11` or `0.9.12-rc.1` with `helm upgrade` and
`--version 0.9.12` without stopping the workers and without changing the values;
only the images and the version change. Compared with `0.9.12-rc.1`, only the
release notes and the in-app release notes change. Its `web` image formats
capacity and Workshop dates in the language picked in Hangar and wraps the
Workshop summary in a work item's properties; the `api` code is unchanged apart
from its tests. The [release notes](../../docs/releases/hangar-v0.9.12.md) list
every change. `0.9.11` is the stable release before it and a supported rollback
target; rolling back from `0.9.12` to it needs no schema change, no queue drain
and no change to the values: run `helm upgrade` with `--version 0.9.11`.
`0.9.12-rc.1` is not a rollback target.

`0.9.11` compared with `0.9.10` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.10`, so
upgrade to it from `0.9.10` or `0.9.11-rc.1` with `helm upgrade` and
`--version 0.9.11` without stopping the workers and without changing the values;
only the images and the version change. Compared with `0.9.11-rc.1`, only the
release notes and the in-app release notes change. It raises axios, domutils,
sanitize-html and postcss-selector-parser past advisories that do not affect
Hangar, and records Plane 1.5.3 as the upstream base, which brings no code
change. The [release notes](../../docs/releases/hangar-v0.9.11.md) give the
reasons. `0.9.10` is the stable release before it and a supported rollback
target; rolling back from `0.9.11` to it needs no schema change, no queue drain
and no change to the values: run `helm upgrade` with `--version 0.9.10`.
`0.9.11-rc.1` is not a rollback target.

`0.9.10` compared with `0.9.9` adds two migrations,
`ext.0040_checklist_due_date_source` and
`ext.0041_checklist_due_date_source_db_default`, which the release's migration
Job applies, and no background task; its templates, schema, values and Secrets
are those of `0.9.9`, so upgrade to it from `0.9.9` or `0.9.10-rc.1` with
`helm upgrade` and `--version 0.9.10` without stopping the workers and without
changing the values; only the images and the version change. Compared with
`0.9.10-rc.1`, the chart is unchanged, the `api` code only adds the checklist
row lock fix, and the upgrade from it runs no migration. The
API now requires an active-trainer assignee on every Workshop, archived and
deleted Workshops free trainer time and withdraw their future calendar
invitations, restricted guests lose access to other people's Workshop
schedules and to the planner, the default checklist is applied on every
creation route, and a Workshop's schedule can be read, replaced and removed
through the v1 API, with stable refusal codes. The
[release notes](../../docs/releases/hangar-v0.9.10.md) list every change
and its upgrade notes. `0.9.9` is the stable release before it and a
supported rollback target; rolling back from `0.9.10` to it needs no schema
change (`ext.0041` gives the new column a database default), no queue drain
and no change to the values: run `helm upgrade` with `--version 0.9.9`.
`0.9.10-rc.1` is not a rollback target.

`0.9.9` compared with `0.9.8` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.8`, so
upgrade to it from `0.9.8` or `0.9.9-rc.1` with `helm upgrade` and
`--version 0.9.9` without stopping the workers and without changing the
values; only the images and the version change. Compared with `0.9.9-rc.1`,
the chart and the application code are unchanged. With
`externalServices.objectStorage.pathStyle: false`, work item export download
links are signed for `externalServices.objectStorage.region`, so check that it
names the bucket's region. Adding work items to a module through the v1 API
records activity and notifies subscribers, more invalid API requests get 400,
rich text in activity and webhook values is sanitized as stored text is, and
the phone sidebar starts collapsed. The
[release notes](../../docs/releases/hangar-v0.9.9.md) list every change
and its upgrade notes. `0.9.8` is the stable release before it and a
supported rollback target; rolling back from `0.9.9` to it needs no schema
change, no queue drain and no change to the values: run `helm upgrade` with
`--version 0.9.8`. `0.9.9-rc.1` is not a rollback target.

`0.9.8` compared with `0.9.7` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.7`, so
upgrade to it from `0.9.7` or `0.9.8-rc.1` with `helm upgrade` and
`--version 0.9.8` without stopping the workers and without changing the
values; only the images and the version change. Compared with `0.9.8-rc.1`,
the chart and the application code are unchanged. GitHub,
GitLab and Gitea now accept sign-ins only while the provider is switched on
under **Authentication** in God Mode: an instance that has a provider's
credentials stored but never switched it on stops accepting its sign-ins until
an administrator switches it on, and on an existing instance the
`IS_<PROVIDER>_ENABLED` environment variable does not change that while
`SKIP_ENV_VAR=1`. Points estimate values that are not numbers are refused, a
v1 API intake item with a name over 255 characters gets 400, and the web app
carries the Plane 1.5.2 phone layout and work item fixes. The
[release notes](../../docs/releases/hangar-v0.9.8.md) list every change
and its upgrade notes. `0.9.7` is the stable release before it and a
supported rollback target; rolling back from `0.9.8` to it needs no schema
change, no queue drain and no change to the values: run `helm upgrade` with
`--version 0.9.7`. `0.9.8-rc.1` is not a rollback target.

`0.9.7` compared with `0.9.6` adds no migration and no background
task. Its chart, that of `0.9.7-rc.1`, adds
`live.shutdownTimeoutSeconds` (default `50`, 3 to 300), the live server's
shutdown deadline, and refuses to render unless it is at least 2 s below
`podDefaults.terminationGracePeriodSeconds` (default `60`); if your values set
a grace period below 52 s, lower the deadline with it. The rest of its
templates, schema, values and Secrets are those of `0.9.6`, so upgrade to it
from `0.9.6` or `0.9.7-rc.1` with `helm upgrade` and `--version 0.9.7`
without stopping the workers. Compared with `0.9.7-rc.1`, the chart and the
application code are unchanged. The `api` code applies the restricted-guest rule to analytics,
epics, reactions, notifications, the activity feed, the dashboard, recents,
page images, relations and search, and limits page re-parenting, cycle
updates, project members, estimates, work item deletes, workspace views,
labels and intake updates to the roles that own them; several of these now
answer 400, and a work item link to a project the caller is not in answers
404 instead of 403. The Spaces short link works only for signed-in project
members; share the board link `/issues/<anchor>` instead. The `live` code
bounds collaboration sockets until a page is authorized, limits frames to
10 MiB and stops promptly. The
[release notes](../../docs/releases/hangar-v0.9.7.md) list every change
and its upgrade notes. `0.9.6` is the stable release before it and a
supported rollback target; rolling back from `0.9.7` to it needs no
schema change, no queue drain and no change to the values: run `helm upgrade`
with `--version 0.9.6`; the `0.9.6` chart ignores `live.shutdownTimeoutSeconds`.

On God Mode paths the `api` code honours only sessions that the God Mode
sign-in marked, so each administrator is signed out of God Mode once after the
upgrade; sign-in and email-change codes have 8 digits; signing in no longer
applies project invitations; a malformed invitation list answers 400; and
`create_instance_admin` needs `--allow-unverified-email` for an account whose
email address is not verified. After a rollback to `0.9.6`, God Mode sessions
opened on `0.9.7` keep working and an 8-digit code already sent still
works until it expires; upgrading again signs the administrators out of God
Mode once more. `0.9.7-rc.1` is not a rollback target.

`0.9.6` compared with `0.9.5` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.5`, so
upgrade to it from `0.9.5`, `0.9.6-rc.1` or `0.9.6-rc.2` with `helm upgrade`
and `--version 0.9.6` without stopping the workers and without changing the
values; only the images and the version change. Compared with `0.9.6-rc.2`,
the chart and the application code are unchanged. Compared with `0.9.5`, the
`api` and `web` code change: a workspace invitation is
accepted from the invitations list, during onboarding or at sign-in only by an
account with a verified email address, and otherwise with the link in the
invitation email; with sign-up disabled, a password sign-up has to carry the
invitation token; publishing a project needs the project admin role; page
updates no longer set the lock state or the archive date; and only a page's
owner or a project admin may lock it. No data migration marks any account
verified; the [release notes](../../docs/releases/hangar-v0.9.6.md) say
which accounts are affected. The first proof of an account's email address ends
every session of the account, deactivates its personal API tokens and, after a
sign-in, replaces its password; instance administrators are exempt.
Integrations that use a personal API token of such an account stop working at
that moment, so rotate those tokens on purpose. `web` also keeps an open
workspace on screen: when the network comes back, it reloads
the workspace's member information behind the open screen instead of replacing
it with a spinner, so after the live server closes a page as too large or
nested too deeply nothing reconnects the page until it is reloaded or another
page is opened, and the limit banner stays; and when that reload finds that the
user is no longer a member of the workspace, it shows the no-access screen
instead of the roles the user had. Every copy of picomatch is pinned within its
release line, 2.3.2 or 4.0.7, and postcss moves from 8.5.25 to 8.5.35; `web`,
`space` and `live` ship postcss through sanitize-html, Vite builds the front
ends with both, and no advisory affects the releases they replace. `0.9.5` is
the stable release before it and a supported rollback target; rolling back
from `0.9.6` to it needs no schema change, no queue drain and no change to the
values: run `helm upgrade` with `--version 0.9.5`. A rollback does not undo
what `0.9.6` did to accounts: verified addresses stay verified, and
deactivated tokens, replaced passwords and ended sessions stay as they are.
`0.9.6-rc.1` and `0.9.6-rc.2` are not rollback targets.
`0.9.5` compared with `0.9.4` adds no migration and no background
task, and its templates, schema, values and Secrets are those of `0.9.4`, so
upgrade to it from `0.9.4` or `0.9.5-rc.1` with `helm upgrade` and
`--version 0.9.5` without stopping the workers and without changing the
values; only the images and the version change. Compared with `0.9.5-rc.1`,
the chart and the application code are unchanged. Of the
application code, only `web` changes: after the live server closes a page as
too large or nested too deeply, it makes no automatic save attempt and shows
the limit banner when the server closes the page, and once Ctrl+S (Cmd+S on
macOS) saves the reduced page it shows that changes are being saved while the
30-second autosave runs; live collaboration on that page stays off until it is
reloaded, except that the browser reconnects when the network comes back, and
the live server then closes the page again after one refused store, hiding the
limit banner for about ten seconds. A Compose upgrade test of a populated
installation from `0.9.4` to `0.9.5-rc.1` passed. The front ends are built with Vite 8.2.6 and `live` carries semver
7.8.6; neither the Vite nor the semver release they replace affected a running
deployment. `0.9.4` is the stable release before it and a supported rollback target;
rolling back from `0.9.5` to it needs no schema change, no queue drain and no
change to the values: run `helm upgrade` with `--version 0.9.4`.
`0.9.5-rc.1` is not a rollback target.
`0.9.4` compared with `0.9.3` adds no migration and no background
task, so upgrade to it from `0.9.3`, `0.9.4-rc.1` or `0.9.4-rc.2` without
stopping the workers. Its chart adds
`application.unboundImageSweep` (`UNBOUND_IMAGE_SWEEP`: `"off"`, `dry-run` or
`"on"`, default `dry-run`) and `application.issueExportRateLimit`
(`ISSUE_EXPORT_RATE_LIMIT`, default `10/hour`) to the API ConfigMap. The
defaults are the API's own, so unchanged values change no behaviour, but the
new ConfigMap checksum restarts the API, Live, worker and scheduler Pods once.
The schema caps the count of every rate value at 999999, and the API refuses a
larger count in any rate variable at startup. Its `api` image refuses JSON
nested deeper than 256 levels before parsing it: a request body with 400
(`json_too_deep`), a form or multipart JSON value as a validation error of its
field. It bounds the nesting of filters, import configurations and identity
provider responses the same way, and of ID tokens and security-key responses
at 32 levels, and returns fixed text for JSON parse errors; `live`
and `web` report a page save refused as nested too deeply. After the live
server closes a page as too large or nested too deeply, the `web` app no longer
re-sends the page in a loop and shows the limit banner; Ctrl+S (Cmd+S on
macOS) saves it once, and after that save succeeds the 30-second autosave
resumes. Its fallback save no longer runs on a page the user cannot edit,
which before sent refused saves whenever the live connection dropped, and its
warning banners clear when live sync returns. The `space`, `admin` and `proxy` code is unchanged. Compared with
`0.9.4-rc.2`, the chart and the application code are unchanged; compared with
`0.9.4-rc.1`, only the `web` image changes, with the save loop fix, so
upgrading from either candidate changes only the images and the version; the
values need no change. A Compose upgrade
test of a populated installation from `0.9.3` to `0.9.4-rc.1` passed, and so
did one from `0.9.4-rc.1` to `0.9.4-rc.2`, in which the save loop was gone.
`0.9.3` is the stable release before it and a supported rollback target;
rolling back from `0.9.4` to it needs no schema change and no queue drain.
If your values set
`application.unboundImageSweep` or `application.issueExportRateLimit`, remove
them first, because the `0.9.3` chart's schema refuses keys it does not know;
then run `helm upgrade` with `--version 0.9.3`. The sweep then runs in `dry-run` and exports are limited to 10 an hour again.
`0.9.4-rc.1` and `0.9.4-rc.2` are not rollback targets.
`0.9.3` adds no migration. Its chart changes one value compared with
`0.9.2`:
`evaluation-postgresql.args` starts the evaluation PostgreSQL with
`log_min_error_statement=panic` and `log_error_verbosity=terse`, so a failed
statement is logged without its text or row values; keep both if you override
that value, and set them on the production profile's external database. Its
templates, schema and Secrets are those of `0.9.2`, and it sets neither
`UNBOUND_IMAGE_SWEEP` nor `ISSUE_EXPORT_RATE_LIMIT`, so the new unbound-image
sweep runs in `dry-run`, which only logs, and each user may start 10 work item
exports an hour. It adds one scheduled task without arguments, which a `0.9.2`
worker discards, so upgrade to it from `0.9.2` or `0.9.3-rc.1` without
stopping the workers.
Its `api` image stores export files without an ACL (an unsigned request gets
403 unless the bucket's own policy grants anonymous read, which the chart does
not set), keeps the row values that database errors quote out of its logs
and the error texts it stores, saves only the sign-in and
sign-out columns of the user row, counts only the sub-work items the caller
can list and answers 400 to malformed date filters. The image upload fix is in
the `web` and `space` images, and the message fix in `web`, `space` and
`admin`. The `live` and `proxy` code is unchanged. Compared with
`0.9.3-rc.1`, the chart and the application code are unchanged; a Compose
upgrade test of a populated installation from `0.9.2` to `0.9.3-rc.1` passed.
Rolling back further, from `0.9.3` to `0.9.2`, needs no schema change, no values change and
no queue drain; it drops the PostgreSQL options and brings back public-read export
files on path-style object storage and database error details in the logs
and in the stored error texts of failed project copies, exports and email
notifications.
After the rollback the `0.9.2` scheduler keeps sending `delete_unbound_images`
every day at 04:30 UTC, because it never removes a schedule entry; a `0.9.2`
worker discards it, which is harmless and stops after
the next upgrade. `0.9.3-rc.1` is not a rollback target.
`0.9.2` adds no migration and changes nothing in the chart compared with
`0.9.1`: its templates, values, schema and Secrets are those of `0.9.1`. It adds
no background task, so upgrade to it from `0.9.1` or `0.9.2-rc.1` without
stopping the workers. Its `api` image
returns a person's email address in any v1 API response, at any `expand=`
depth and in intake `source_email` and invitations, only to workspace members
above guest, and always the caller's own; webhook payloads still carry
addresses. The `proxy` image, which the chart does not deploy, moves to Caddy
2.11.9 for Compose, Swarm and the all-in-one image; on Kubernetes the ingress
or gateway applies the upload limit. The `web`, `admin`, `space` and `live`
code is unchanged. Compared with `0.9.2-rc.1`, the chart and the application
code are unchanged. Rolling back further, to `0.9.1`, needs no schema change, no
values change and no queue drain, and brings back other people's email
addresses for a guest's API key. `0.9.2-rc.1` is not a rollback target.
`0.9.1` adds no migration and changes nothing in the chart compared with
`0.9.0`: its templates, values, schema and Secrets are those of `0.9.0`. It adds
no background task, so upgrade to it from `0.9.0` or `0.9.1-rc.1` without
stopping the workers. Its `api` image lets a restricted guest list only the
sub-work items they created, accepts the sub-work item list's `group_by` only
from a fixed set of keys, counts only active memberships in project search and
the v1 project endpoints, shows public projects there only to workspace members
above guest, scopes the workspace estimates list by role without caching it,
returns member email addresses from the v1 member endpoints only to workspace
members above guest, lists active project members only, hides other members'
email from guests in the workspace user profile, returns no provider tokens from
the connected-accounts API, bounds the size and time of link preview and webhook
responses, applies the v1 work item `state`, `parent` and `type` fields instead
of ignoring them, records sign-ins without a `User-Agent` header or a provider's
avatar or name, and runs Django 5.2.20. Its `web` and `space` images read an
editor image's asset key only from a UUID or a single plain path segment. It
raises `ws` to 8.23.0 and 7.5.14, `dompurify` to 3.5.0 and the `proxy` image's
Caddy `compress` module to v1.20.2. Compared with `0.9.1-rc.1`, the chart is
unchanged and only the `api` code changes, in the `api` image and the all-in-one
image that bundles it, with the sign-in fix the release notes describe. Rolling
back further, to `0.9.0`, needs no schema change, no values change and no queue
drain, and brings back the previous visibility, email and account rules,
unbounded link preview and webhook reads, ignored v1 field names, sign-in that
fails without a `User-Agent` header or a provider's avatar or name, and the
dependency versions with their advisories. `0.9.1-rc.1`, `0.9.0-rc.1` and
`0.9.0-rc.2` are not rollback targets.
`0.9.0` adds no migration and changes nothing in the chart compared
with `0.8.0`: its templates, values, schema and Secrets are those of `0.8.0`,
and it exposes none of the rate settings its `api` image adds, so on
Kubernetes they keep their defaults. Stop the `worker`, `mail-worker` and
`import-worker` Deployments before `helm upgrade` to it from `0.8.0`: its API
hands forgotten-password requests to a background task that `0.8.0` workers
discard and log whole, email included
([Workers before the API](../../docs/kubernetes/operations.md#workers-before-the-api)).
From `0.9.0-rc.1` or `0.9.0-rc.2`, whose workers already run that task,
upgrade without stopping them.
Its `api` image limits sign-in, magic codes, God Mode, forgotten-password
requests and current-password checks per account, answers every
forgotten-password request the same way and mails a link only to accounts that
may use it, refuses a malformed `CORS_ALLOWED_ORIGINS` at startup and never
allows every origin, and records the client address that `numProxies` selects
(the rightmost `X-Forwarded-For` entry when it is unset). With `numProxies`
set, its rate limits key IPv6 clients on their /64. It checks every rate at
startup and applies the per-user upload limit to every route that stores a
file. Its `web` and `space` images serve password reset pages that drop the
link from the address bar and send `Referrer-Policy: strict-origin`, and
`space` adds the boards' forgot-password and reset pages. The `web` and
`admin` access logs record the path only, without query string or Referer.
Its `web` image makes its sign-in, onboarding and workspace redirects once,
after rendering, replacing the history entry, and its sign-in shows a notice after a password reset. Compared
with `0.9.0-rc.2`, the chart and the application code are unchanged; the
`0.9.0-rc.1` `web` image could freeze the page for a signed-in user on `/`
(where every password sign-in ends) or on the sign-up, forgot-password,
reset-password or onboarding page, which `0.9.0-rc.2` fixed. Rolling back
further, to `0.8.0`, needs no schema change and no values change, but first
stop the API and let the `0.9.0` or later workers drain the queue, as
[Rolling back from a release that added a background task](../../docs/kubernetes/operations.md#rolling-back-from-a-release-that-added-a-background-task)
describes; it brings back sign-in limited per address only, reset mail for
deactivated and bot accounts, an empty origin list that allows every origin,
client addresses taken from the leftmost `X-Forwarded-For` entry, and the
combined access log format with query strings and Referer. `0.9.0-rc.1` and
`0.9.0-rc.2` are not rollback targets.
`0.8.0` adds no migration and changes no chart template or Secret
compared with `0.7.0`, but its values schema now
refuses a `contentSecurityPolicy.spaceFrameAncestors` value other than
`'self'`, `'none'` on its own, or `https://host[:port]` origins separated by
single spaces, so correct such a value before `helm upgrade`. Its `space` image
sends the web app's security headers on every page, lets other sites frame only
board pages, opens sign-in from a framed board in a new tab (a sandboxed frame
needs `allow-popups` and `allow-popups-to-escape-sandbox`), and adds
`X-Content-Type-Options` and `Referrer-Policy` to its static files. Its `web`,
`space` and `admin` images copy over plain http and report whether each copy
worked, and its `web` image lets the create work item and intake dialogs take a
pasted image and moves a workspace draft to a project again, saving the
property values entered in the move dialog on the new work item. Its `api` image logs request paths without query strings, redacts
credentials in its API activity log and no longer stores response bodies there,
turns off explicitly the uvicorn and gunicorn access logs that earlier releases
left configured, keeps pending images visible only to their uploader until
they are bound, no longer lets the bulk endpoint move an image between work
items or drafts, and limits uploads per user. Compared with `0.8.0-rc.1`, the
chart is unchanged and only the `web` image changes in behaviour, with the
draft move to a project; its new translations also ship in the shared
translation files of the `space` and `admin` images. The `live`, `api` and
`proxy` code is unchanged since `0.8.0-rc.1`. Rolling back further, to
`0.7.0`, needs no schema change and no values change, but brings back the previous Spaces headers and embedding rules, copy buttons that
do nothing over plain http, the `api` logs with query strings, password-reset
tokens in the path, credential headers other than `X-Api-Key`,
`Authorization` and `Cookie`, and request and response bodies, the 400 when a
create dialog takes an image, the bulk endpoint that moves images and the
draft move that always fails. Images pasted on `0.8.0` or `0.8.0-rc.1` that are still pending (for example from a
create dialog closed without saving) become readable by every member of their
project, guests included, and can be deleted under `0.7.0`'s rules. The upload
limit does not apply there. `0.8.0-rc.1` is not a rollback target.
`0.7.0` adds no migration and no chart change compared with `0.6.0`.
Its `web` and `space` images move the editor's menus, popovers, tables and
image controls to the upstream Plane 1.5.0 design, return keyboard focus to the
editor after a callout colour, an image alignment or the link view, and in the
`web`, `space` and `live` images editor links accept only `http`, `https`,
`mailto` and `tel` addresses: an existing link with another scheme loses its
link and keeps its text when its content is next converted. Its `live` image
checks PDF export requests, prints emoji, callout emoji and mentions in the PDF
from a bundled font, including emoji typed in the editor, keeps a PDF link
clickable only for `http`, `https`, `mailto` and `tel` addresses, and no longer
logs an unhandled rejection when a page too large to save is closed. Its `live`
request log no longer records cookies, credential headers or query strings, and
every entry the `live` server writes through its logger is scrubbed of
credentials; logs written by earlier releases are not rewritten, so restrict
who can read them, and consider ending sessions and changing `LIVE_SERVER_SECRET_KEY`
in the Secret named by `existingSecrets.live.name` (then restart the `live` and
`worker` Deployments) if they may have been exposed; the Kubernetes guide's
0.7.0 and 0.7.0-rc.2 upgrade notes give the commands. Its `api` image lets a
new work item comment take a pasted image and binds comment images only for
their uploader, to a comment the uploader may edit; every upload follows the
work item's visibility, and a published board serves only the images it shows.
Rolling back further, to `0.6.0`, needs no schema change and no values change, but brings back
the editor's previous design, links with any scheme, the 400 when a new comment
takes an image, the looser comment image binding, the unchecked PDF export
request, the PDF export that prints emoji as broken characters and the `live`
request log with full headers and query strings; links already dropped on
`0.7.0`, `0.7.0-rc.1` or `0.7.0-rc.2` do not come back. `0.7.0-rc.1` and
`0.7.0-rc.2` are not rollback targets.
`0.6.0` adds no migration and no chart change compared with `0.5.0`.
Its `web` image moves the rest of the web app to the upstream Plane 1.5.0
design; in the `web`, `space` and `live` images the editor's Markdown
serializer writes a callout's logo only when it is a single emoji or a plain
icon name; and the visual test seed command in its `api` image refuses to run
without an explicit opt-in. Rolling back further, to `0.5.0`, needs no schema change and no
values change, but brings back the visual test seed command that runs without
an opt-in, the callout logo that the editor's Markdown serializer writes
unchecked, the workspace active cycles upsell page, the old callout logo
picker, and the web app's profile, notifications, home page and Hangar's own
screens on the previous design.
`0.5.0` adds no migration and no chart change compared with `0.4.0`.
Its `api` image keeps worklog entries, which carry the logged time, from
project guests in the profile activity feed and its export, the public API's
activity list and detail, and work item notifications, and it refuses intake
writes on a project whose intake is turned off or missing; through `/api/v1/`
that now includes updating and deleting intake items while intake is turned
off, which API clients may notice. Rolling back further, to `0.4.0`, needs no schema change and
no values change, but brings back the worklog entries for guests on those
surfaces, the intake endpoint that answers 500 and leaves a stray work item,
the "Upgrade" button on the active cycles page that links off the instance
regardless of the external links switch, and the web app's work items, cycles,
modules, views, pages and intake on the previous design. Rolling back further,
to `0.3.0`, needs no schema change and no values change either.
`0.4.0`'s license migration `0025` only adds the configuration row
behind the God Mode switch "Members can invite to workspaces", which is off
after an upgrade from `0.3.0`, so workspace members can no longer invite people
until an operator turns it on. Its workers no longer log task arguments, which
held password-reset tokens and sign-in codes up to `0.3.0`; logs written before
the upgrade are not rewritten, so restrict who can read them. Rolling back to
`0.3.0`, the row stays and `0.3.0` does not read it.
That rollback also brings back a public board API that names every project member,
workspace members who can manage any pending invitation and the worker log of
task arguments, and stops recording page versions. Rolling back further, to
`0.2.2`, needs no schema change or values change either, but brings back the
previous God Mode design and its secret fields that a browser could fill with a
saved password. Rolling back further, to `0.2.1`,
needs no schema change or values change either, but brings back the God Mode
sessions that survive clone detection and the concurrent-sign-in race that
`0.2.2` fixes. Rolling back further, to `0.2.0`,
needs no schema change or values change either, but also brings back the
Markdown parsing denial of service that `0.2.1` fixes.
Rolling back further, to `0.1.4`, needs no schema change or values change either,
but brings back the `0.1.4` real-time collaboration bug, in which concurrent
edits to one page are lost. Rolling back further, to `0.1.3`, needs
`application.numProxies` removed from the values first, because the `0.1.3`
schema rejects it. Rolling back past `0.1.3` needs no schema change either (the
`db.0136` index can stay). From `0.1.0`,
rolling back to `0.1.0-rc.72`, or further to `rc.71`, `rc.70` and `rc.69`, needs
no schema change. Rolling
back past `rc.69` needs migration `db.0135` reversed first. The
[Kubernetes documentation](../../docs/kubernetes/README.md) lists the full rollback
chain and its limits.

## Deployment profiles

| Profile      | Stateful services                                        | Intended use                   | Status                                   |
| ------------ | -------------------------------------------------------- | ------------------------------ | ---------------------------------------- |
| `evaluation` | Bundled PostgreSQL, Valkey, RabbitMQ, and object storage | Labs and compatibility testing | Live-qualified on AMD64                  |
| `production` | Operator-managed external services                       | Durable deployment model       | Available for qualification, unsupported |

Both profiles use the same Hangar application images, Restricted-compatible
security contexts, pre-existing Secret interface, public routing, and
default-deny NetworkPolicies.

## Optional secure email workload

Secure email is disabled by default. Setting `mail.enabled=true` adds a dedicated
`mail-worker` for Amazon SES API submission, feedback processing, audit receipts,
suppression handling, and optional OpenPGP encryption. Only that workload receives
the mail service account or optional SES/SQS credential references; the chart does
not create AWS identities, queues, topics, configuration sets, or DNS records.

Before enabling it, read the
[email security model](../../docs/email-delivery-and-openpgp.md), configure the
required resources with the
[SES operations guide](../../docs/aws-ses-email-operations.md), and review the
[Helm values and Secret contract](../../docs/kubernetes/configuration.md#secure-email-delivery).

## Optional Todoist import workload

Todoist imports are disabled by default. Setting `todoistImports.enabled=true`
renders a dedicated `import-worker` that consumes only the `imports` queue and
receives the private import-bucket credential interface. The values contract
also bounds API rates, concurrent user/workspace jobs, rolling workspace rows,
active source bytes, worker concurrency/prefetch, resources, replicas, and an
optional PDB. Invalid rates or numeric ranges are rejected during rendering.

Before enabling it, provision and test the distinct private import bucket, apply
the database migration, and verify PostgreSQL, Valkey, RabbitMQ, the Beat worker,
and the import worker. Follow the
[operator configuration](../../docs/kubernetes/configuration.md#todoist-import-admission-and-worker),
[runbook](../../docs/kubernetes/operations.md#operate-todoist-imports), and
[user/security guide](../../docs/importing-from-todoist.md).

## Limits per client address

From chart `0.9.15`, `application.anonRateLimit` (default `30/minute`)
limits API requests without a session, and `application.instanceRateLimit`
(default `300/minute`) separately what every page load reads. Both count per
client address, which `application.numProxies` selects, and render as
`ANON_RATE_LIMIT` and `INSTANCE_RATE_LIMIT` in the API ConfigMap. An empty or
missing value means the default. See
[Client IP and rate limiting](../../docs/kubernetes/README.md#client-ip-and-rate-limiting).

## Unbound-image sweep and export rate

`application.unboundImageSweep` (`"off"`, `dry-run` or `"on"`; default
`dry-run`, which deletes nothing and only logs) and
`application.issueExportRateLimit` (DRF rate syntax; default `10/hour`) render
as `UNBOUND_IMAGE_SWEEP` and `ISSUE_EXPORT_RATE_LIMIT` in the API ConfigMap,
which the API, every worker, the scheduler and the migrator read. The schema
refuses any value the API would refuse at startup; quote `"on"` and `"off"` in a
values file. Changing either restarts the Pods that carry the ConfigMap
checksum. See the
[configuration reference](../../docs/kubernetes/configuration.md#unbound-image-sweep-and-work-item-export-rate).

## Evaluation PostgreSQL options

`evaluation-postgresql.args` starts the evaluation PostgreSQL with
`log_min_error_statement=panic`, `log_error_verbosity=terse` and, in charts after
`0.9.12`, `jit=off`. Keep all three when overriding the list. An external
database needs the same settings; see
[Database error logging](../../docs/kubernetes/README.md#database-error-logging) and
[PostgreSQL JIT compilation](../../docs/kubernetes/README.md#postgresql-jit-compilation).

## Background worker processes

From chart `0.9.16`, webhooks, exports, project copies and other slow tasks run
in a Deployment of their own, `external-worker`, so that activity, notifications and
sign-in codes do not wait for them. Only a task that has waited there for six hours
moves to `worker` and can delay it. `externalWorker.enabled` (default `true`) renders
the Deployment and `EXTERNAL_QUEUE_ENABLED`, which fills its queues; `false` leaves
these tasks to `worker`.

`worker.concurrency`, `externalWorker.concurrency` and `mail.worker.concurrency` set
the processes of each Pod. The default, `null`, means one per CPU core of the node,
up to 4 and 2, for `worker` and `mail-worker`, and one per two cores, from 2 to 4, for
`external-worker`; charts up to `0.9.15` always started one per core. The values
render as `CELERY_WORKER_CONCURRENCY`, `EXTERNAL_WORKER_CONCURRENCY` and
`EMAIL_WORKER_CONCURRENCY` in the Deployment that reads them. If you raise
`externalWorker.concurrency`, raise `externalWorker.resources.limits.memory` too: the
default of `2Gi` is too low for 16 processes under load. See
[Background worker processes](../../docs/kubernetes/README.md#background-worker-processes).

## API database connections

From chart `0.9.14`, `api.databasePoolSize` (default `20`, `0` for none)
limits the database connections each of the `api.gunicornWorkers` keeps open and
reuses. With the defaults the API uses up to 40, and up to 80 during an upgrade.
See [API database connections](../../docs/kubernetes/README.md#api-database-connections).

## Prerequisites

- Kubernetes 1.30 through 1.36, including 1.36.2;
- Helm 4.2;
- AMD64 nodes;
- a TLS-enabled ingress controller or Gateway API implementation with WebSocket support;
- a CNI that enforces `NetworkPolicy`;
- pre-existing application and TLS Secrets; and
- a default `StorageClass` or explicit storage classes for evaluation.

Live PDF export validates and pins outbound image connections before rendering.
Keep `live.pdfAssetAllowedHosts` empty for public storage origins; add only an
exact operator-trusted hostname when presigned URLs intentionally use a private
storage service. The `hangar-live` shared secret is mounted into Live and the
general worker because `/convert-document/` is an authenticated server-to-server
route.

The chart does not install cluster infrastructure such as an ingress/Gateway controller,
cert-manager, CNI, CSI driver, external secret operator, or telemetry collector.

Product help links are configured under `branding`. Documentation, issue, and
private-security-report links default to the Hangar GitHub repository. Set
`branding.termsUrl` and `branding.privacyUrl` only when the operator has applicable
policies; empty values make the UI show the AGPL source notice instead of inventing
vendor terms or a support relationship.

## Release packages and source checkouts

Install only a published release package. Published packages contain immutable
digests for the five Hangar application images. The source chart intentionally
contains all-zero application digests so an unstaged source checkout fails
closed.

Release `0.9.0` is available from the
[GitHub Release](https://github.com/szymczag/hangar/releases/tag/hangar-v0.9.0)
and GHCR. Follow the [verification guide](../../docs/kubernetes/security.md)
before admitting the package to a controlled environment.

## Chart layout

| Path                       | Purpose                                                          |
| -------------------------- | ---------------------------------------------------------------- |
| `Chart.yaml`, `Chart.lock` | Chart metadata and locked evaluation dependencies                |
| `charts/`                  | Vendored dependency archives                                     |
| `values.yaml`              | Complete source defaults with fail-closed application digests    |
| `values.schema.json`       | Helm value validation and security invariants                    |
| `examples/`                | Production and evaluation operator examples                      |
| `templates/`               | Hangar workloads, Services, Ingress, policies, and migration Job |
| `scripts/`                 | Dependency verification and release staging                      |
| `tests/`                   | Render-policy and ephemeral-cluster qualification harnesses      |
| `DEPENDENCIES.md`          | Dependency hashes, image digests, and qualification toolchain    |

## Canonical public URL and Gateway API

`publicUrl` is the installation's single external origin. The chart uses it for
backend host/CORS settings, Live, all five frontend URL variables, TLS host
matching, and a generated runtime `config.js`. Published frontend images carry
no origin of their own: without a runtime file they use the page's origin, and
the chart's file names `publicUrl` so an operator can change the hostname
without rebuilding static assets. The runtime file supplies
the Live origin and `/live` base path together, keeping collaboration
WebSockets on the route exposed by both the proxy and Live service.

Set `gateway.enabled: true` to use Gateway API. This suppresses the NGINX
`Ingress` and renders explicit routes for `/god-mode/`, `/spaces/`, `/live/`,
`/api/`, and `/`; exact paths without their trailing slash receive a 308
method-preserving redirect. See `examples/gateway-values.yaml` for an
Envoy-backed Gateway with TLS termination. Gateway users must also choose the
matching `networkPolicy.ingressController.preset`; the schema rejects Gateway
API with the default `nginx` preset.

Evaluation installs additionally route the configured `/<bucket>` path to the
bundled SeaweedFS S3 service so browser presigned uploads do not fall through to
the web frontend. The separate `externalServices.objectStorage.importBucket` is
server-only and is never added to Ingress or Gateway routes. Only that S3 port
serves objects: the store's filer and volume ports refuse unsigned requests,
and its telemetry, admin UI and WebDAV are disabled.

## Validate a source change

Dependencies are vendored and locked so validation does not silently select a
new upstream chart.

```bash
charts/hangar/scripts/verify-dependencies.sh
charts/hangar/tests/render-policy.sh
```

CI additionally runs Helm linting and packaging, negative schema cases,
Kubernetes 1.36.2 schema validation, kube-linter security checks, and shell syntax
tests.

The source chart cannot be passed directly to the live harness because its
application digests are invalid by design. Maintainers stage release or preview
image digests with `charts/hangar/scripts/prepare-release.sh`, then run:

```bash
mkdir -p .local/hangar-e2e-bin
charts/hangar/tests/install-e2e-tools.sh .local/hangar-e2e-bin
PATH="$PWD/.local/hangar-e2e-bin:$PATH" \
  charts/hangar/tests/e2e-kind.sh /path/to/staged/hangar-chart
```

The harness creates an ephemeral AMD64 Kind cluster and exercises the evaluation
profile. It is destructive only to that disposable cluster.

## Security invariants

Chart changes must preserve:

- immutable release image digests;
- non-root, read-only, Restricted-compatible workloads;
- no chart-created RBAC or ServiceAccount token mounts;
- pre-existing Secrets rather than Helm-managed credential values;
- mandatory TLS ingress or Gateway routing and NetworkPolicy;
- bounded, revision-scoped migration Jobs;
- schema-validated values for anything that ends up in a response header, such
  as `contentSecurityPolicy.spaceFrameAncestors` (`'self'`, `'none'` alone, or
  https origins separated by single spaces; see
  [Embedding published boards](../../docs/kubernetes/README.md#embedding-published-boards)); and
- privacy-by-default application configuration.

The normative implementation and release requirements are maintained in the
[Kubernetes delivery plan](../../docs/kubernetes-deployment-plan.md).
