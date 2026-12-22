## Security and privacy

`0.9.10` is a Workshop Planner release. These notes cover everything it brings
compared with `0.9.9`: Workshop rules that hold on every route, archived and
deleted Workshops that free trainer time and withdraw their invitations, a
schedule history with checklist dates that follow it, a Workshop schedule in the
public API, a planner that asks before it deletes and explains why a save was
refused, a Workshop Planner that is translated, accessible and reachable from
the command palette, an upstream commit in the build identity dialog that
matches the release, calendar selections that survive a `SECRET_KEY` rotation,
and the Live address on Compose and the all-in-one image. Its release
candidate, `0.9.10-rc.1`, had the same code except for the checklist row lock
fix (#684); that fix, the in-app release notes and the test summaries under
known limitations are new.

**Workshop rules hold on every route.** A Workshop needs at least one
assignee, every assignee an active trainer, and a scheduled Workshop keeps its
type. Until now only the public API enforced this. The app now does too: work
item create and update, intake acceptance and draft publish answer 400 with
the public API's fields and messages, for example
`{"assignees": ["A Workshop requires at least one trainer."]}`. The trainer
rule is checked when a work item becomes a Workshop or its assignees change,
so a Workshop whose trainer was suspended can still be renamed or moved
between states. Intake triage is exempt: a guest's intake submission that
names a trainer waits for acceptance, and the rules apply when it is accepted.
The planner refuses to schedule a plan whose trainer is not an assignee and
cannot hold work in the Workshop's project (not an active project member with
role Member or above): it answers 409 with `unassignable_trainer_ids` and
keeps the hold.

**Archived and deleted Workshops free trainer time.** A deleted Workshop
counts nowhere, past sessions included: not in conflicts, the team ledger,
workload, the training report or invitation links. An archived Workshop keeps
every session that has started, including one in progress; only its sessions
that have not started stop taking time. The calendar follows: the reconciler
withdraws the invitations of sessions not yet started when a Workshop is
archived, and of sessions not yet ended when it is deleted, and sends them
again when it is restored, while invitations for sessions that have ended stay
in trainers' calendars. A re-sent invitation is
confirmed. A conflict check now reaches as far as a session's buffers do:
preparation and travel up to two days before it and travel up to one day after
it.

**Guests see only the Workshop schedules they may open.** A restricted guest
gets 403 from the app's schedule endpoint for a Workshop they did not create,
as for that work item's attachments. The Workshop Planner page shows "not
authorized" to guests and when capacity planning is off, and loads no capacity
data for them. The planner's Workshop search offers only projects where the
user is a member with role Member or above, and only live work items. Replaying
a schedule request needs role Member or above. The "Workshop checklists"
settings link appears only when capacity planning is on.

**Schedules keep a history, and checklist dates follow them.** Scheduling,
rescheduling and removing a Workshop's sessions writes a history entry with
the sessions before and after, in the Workshop's time zone, and notifies the
work item's subscribers; saving identical sessions writes nothing. Each
checklist due date that a reschedule moves writes an ordinary due date entry on
the subtask. A reschedule moves only the dates the checklist set; a date
changed by hand, in the app, the public API or the timeline, stays where it was
put. Dates count from the earliest session, in the project's time zone.

**The default checklist is applied on every route.** Creating a Workshop in
the app or the public API, importing one from the calendar, changing a work
item's type to Workshop and accepting an intake Workshop all apply the
workspace's default checklist. Applying it again adds nothing, also after a
subtask was renamed. The planner's "Create workshop" form lets the coordinator
choose the checklist: the default is preselected, another template is added on
top of it, and "No checklist" is offered only when the workspace has no
default.

**A Workshop's schedule can be managed through the public API.** `GET`, `PUT`
and `DELETE` on
`/api/v1/workspaces/<slug>/projects/<project_id>/work-items/<issue_id>/workshop-schedule/`
read, replace and remove a Workshop's sessions with an API token; the
deprecated `issues/` prefix answers the same way. They go through the schedule
editor's service, so validation (400), collisions (409), calendar sync,
checklist dates, the history entry and the capacity audit entry are the same as
in the app. GET is open to project admins, members and guests, with the guest
rule of every v1 work item route (404); PUT and DELETE are for admins and
members. The endpoints answer 404 when capacity planning is off, when the
project does not offer Workshops and when the work item is not a Workshop. A
session date that is not a string or not a real date, such as `2027-01-32`,
now gets 400 on both APIs instead of a server error.

**The Workshop Planner asks before it deletes and says why a save failed.**
"Remove all" sessions and "Delete plan" open a confirmation that says what
goes. A refused save shows the server's reason in the user's language, with
the session number and trainer, and an unknown refusal shows the server's text
instead of generic advice. A failed plan list or Workshop search shows an
error with Retry instead of an empty list. The sessions widget keeps unsaved
edits through a background refresh and says "Unsaved changes". The planner and
the widget both use the profile's time zone, or the browser's when the profile
has none; the planner used UTC before. "Create workshop" in the planner starts
with the trainer of the chosen slot or hold as assignee, and is disabled with a
hint until a time with a trainer is chosen. Saved plans load 50 at a time with
"Load more", and the Workshop search also finds `IDENT-123`, `123` and `#123`.

**Schedule refusals carry a stable code.** A refused schedule answers
`{"error", "code", "params"}` on the app route and the public API route, for
example `{"error": "Session 2 may not exceed seven days.", "code": "too_long",
"params": {"session": 2}}`. `error` keeps its English sentence; `code` is
stable and is what a client should branch on, and `params` holds the values
the sentence names.
[Workshop Planner](../capacity-planner.md#schedule-refusals) lists every code.
The sessions widget translates a refusal by its code.

**Planner bookings are recorded in the schedule history.** A session booked
through the planner now writes the schedule history entry, as the schedule
editor and the public API do. Replaying a booking adds nothing.

**A project copy never leaves a Workshop without a trainer.** A copied
Workshop keeps its trainer assignees who are members of the copy. A Workshop
that would be left without an active-trainer assignee is copied as a Task, and
its Workshop property values are dropped; the copy job counts these as
`workshops_retyped`.

**The Workshop Planner is accessible and in the command palette.** The
planner's fields, trainer checkboxes and selects are the app's standard
controls, and the Workshop picker is a searchable list that Escape and a click
outside close. Each trainer's "When?" button and each slot's "Reserve for 72
hours" and "Schedule workshop" buttons are named for the trainer, day and time
for screen readers, and closing the nested work item dialog returns focus to
"Create workshop". The command palette offers "Go to Workshop planner" to
workspace admins and members while capacity planning is on. The capacity links
in the workspace sidebar are now ordinary sidebar rows that mark the current
page; they cannot be pinned or hidden and stay shown while capacity planning
is on.

**The build identity dialog names the upstream release it is built on.** In
0.9.8 and 0.9.9 the dialog showed "Built on Plane 1.5.2 (917b23a6)": the
version was right and the code was 1.5.2, but 917b23a6 is the commit of Plane
1.4.0. The dialog now shows the commit of the v1.5.2 tag (15b99aa0), recorded
as `package_revision` in UPSTREAM_BASE.json and checked against upstream in
CI.

**Calendar selections survive a SECRET_KEY rotation.** After an upgrade with
HANGAR_ROTATE_SECRET_KEY=1 the calendar picker showed no calendar selected,
although availability still used the selection. The picker now reads the
selection from the encrypted calendar IDs, so the marks come back after the
upgrade to 0.9.10 with no action. Trainings imported from Google still have to
be linked again after a rotation.

**The Live address is no longer accepted as a write origin.** The API's
session origin check no longer admits `LIVE_BASE_URL`'s origin for
cookie-authenticated writes. Live calls the API from the server without an
`Origin` header, and CORS already left it out; with the all-in-one default,
`http://localhost:3005`, the entry would have admitted a page on the user's own
machine.

**parse5 is raised to 8.1.1.** parse5 7.3.0 hangs on malformed Unicode
surrogate input (CVE-2026-133245). It ran in the `space` image, through the
HTML-to-Markdown converter of the shared utilities, and in the test tooling.
Both paths now use parse5 8.1.1.

**Hangar AI keeps its name in every language.** The sidebar entry of the AI
assistant reads "Hangar AI" in every locale; ten locales had translated it as
"AI chat". Two unused strings are removed, and the branding check rejects
translated forms of the name.

**The Workshop Planner is translated into every language.** The planner, the
Workshop sessions widget, the schedule property, Workshop checklists, My
capacity and the Google Calendar connection, Import from calendar, Team
capacity and the Training report are translated into all 19 locales, with each
language's plural forms; in English, "1 conflicts" and "1 workshops" now read
"1 conflict" and "1 workshop". The translations are machine-made and have not
had a native-speaker review.

Applying the default checklist on a type change or intake acceptance takes a
no-key row lock on the work item, so it no longer deadlocks with the work
item's activity task (#684). The release candidate's stack test saw one such
deadlock; the activity task lost it, no data was lost and the request took
about a second longer.

A work item deleted while emails about it were still pending no longer logs a
worker error with a traceback. The pending emails are dropped as before, and
the worker writes one info line naming the missing work item and receiver by
ID.

No other security or privacy behaviour changes.

## Migrations and compatibility

**Upgrade notes.** Read these before you upgrade:

1. **The API requires an active-trainer assignee on every Workshop.** Scripts,
   integrations and people that create Workshops in the app, or turn work items
   into Workshops, without a trainer assigned now get 400. Assign an active
   trainer first. Existing Workshops that break the rule are not changed and
   can still be renamed or moved; the rule applies when their type or
   assignees change. The planner refuses (409) a trainer who cannot hold work
   in the Workshop's project; add that trainer to the project with role Member
   or above.
2. **Archived and deleted Workshops withdraw their future invitations.** On
   the first reconciler run after the upgrade, invitations are withdrawn from
   trainers' Google calendars for sessions not yet started (archived
   Workshops) or not yet ended (deleted Workshops). A session of an archived
   Workshop that is already in progress keeps its invitation, and past events
   stay. Before upgrading, this read-only query counts the invitations of
   archived Workshops that the run will withdraw (`ahead`) and those it leaves
   alone (`in_progress` and `ended`):

   ```sql
   SELECT
     count(*) FILTER (WHERE e.desired_ends_at <= now()) AS ended,
     count(*) FILTER (WHERE s.starts_at <= now()
                        AND e.desired_ends_at > now()) AS in_progress,
     count(*) FILTER (WHERE s.starts_at > now()) AS ahead
   FROM ext_workshop_session_calendar_events e
   JOIN ext_workshop_sessions s   ON s.id = e.session_id
   JOIN ext_workshop_schedules sc ON sc.id = s.schedule_id
   JOIN issues i                  ON i.id = sc.issue_id
   WHERE e.deleted_at IS NULL
     AND e.intent = 'present'
     AND i.archived_at IS NOT NULL;
   ```

   Unarchive any Workshop whose invitations should stay before you upgrade.

3. **Guests lose access to other people's Workshop schedules and the
   planner.** A restricted guest gets 403 (app) or 404 (public API) for the
   schedule of a Workshop they did not create, and the Workshop Planner page
   refuses guests.
4. **The default checklist is applied on every creation route.** Workshops
   created through the public API, imported from the calendar, given the
   Workshop type or accepted from intake now get the workspace's default
   checklist. Integrations that applied it themselves afterwards do no harm,
   because applying it again adds nothing.
5. **The schedule endpoints are in the public API, PUT outside the published
   schema.** PUT on the v1 workshop-schedule endpoint is not in the published
   API schema (the schema omits PUT methods); it is documented in
   [Workshop Planner](../capacity-planner.md#scheduling-through-the-public-api).
   GET and DELETE are in the schema under "Work Items".
6. **`LIVE_BASE_URL` has a default on Compose and the all-in-one image.**
   Compose and Swarm pass `LIVE_BASE_URL=http://live:3000` to the API, the
   workers and the migrator, and the all-in-one image sets
   `http://localhost:3005`, so the API now converts the descriptions of
   duplicated pages and copied work items through Live, as on Kubernetes.
   Before, the step was skipped and work item copies reported
   `work_items:descriptions-not-reconverted`. No `plane.env` edit is needed:
   the default applies after `./setup.sh upgrade`. An explicit value still
   wins.
7. **Calendar picker marks come back after a `SECRET_KEY` rotation.** An
   installation that rotated its key with `HANGAR_ROTATE_SECRET_KEY=1` needs no
   command to rebuild the marks; the picker reads the encrypted calendar IDs.
8. **Schedule refusals carry `code` and `params`.** Integrations that matched
   the `error` text of a refused schedule keep working, because the text is
   unchanged; switch to `code`. Project copies turn a Workshop that would have
   no trainer in the copy into a Task, counted as `workshops_retyped`.
9. **`makemigrations --check` works inside the API image.** The image ships
   `migrations_lockfile.txt`; before, the check exited 2 after "No changes
   detected".

**From 0.1.0 or an earlier release candidate.** An installation created by the
`0.1.0` installer can upgrade to this release directly; no intermediate
release is needed. Two points need care:

- The `0.1.0` installer never generated `SECRET_KEY`, so such an installation
  usually still has the template value. With
  `ENABLE_GOOGLE_CALENDAR_CAPACITY=1`, `setup.sh upgrade` then stops with
  `ERROR: SECRET_KEY in plane.env is empty or a published template value`
  before it stops or changes anything, and Hangar keeps running. Run it again
  as `HANGAR_ROTATE_SECRET_KEY=1 ./setup.sh upgrade`. The key and
  `LIVE_SERVER_SECRET_KEY` are replaced, so everybody, God Mode administrators
  included, is signed out once, and pending password-reset links stop working.
  Google tokens, God Mode secrets, free/busy and calendar selections keep
  working; trainings imported from Google have to be linked again.
- Never run the `setup.sh` of `0.1.0` or an earlier release candidate for
  `install` or `upgrade`. It reads `plane.env` values only up to the second
  `=`, so it truncates every value that contains one, such as
  `CALENDAR_TOKEN_ENCRYPTION_KEYS`, and writes them back damaged. That script
  also has no `update-script` action, so replace it by hand with this
  release's script and check it before running it, from the folder that holds
  `setup.sh` and `plane-app/`:

  ```sh
  mkdir -p hangar-v0.9.10 && cd hangar-v0.9.10
  curl -fsSL -O https://github.com/szymczag/hangar/releases/download/hangar-v0.9.10/setup.sh -O https://github.com/szymczag/hangar/releases/download/hangar-v0.9.10/SHA256SUMS -O https://github.com/szymczag/hangar/releases/download/hangar-v0.9.10/SHA256SUMS.sigstore.json
  cosign verify-blob --bundle SHA256SUMS.sigstore.json \
      --certificate-identity https://github.com/szymczag/hangar/.github/workflows/build-branch.yml@refs/tags/hangar-v0.9.10 \
      --certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS
  sha256sum --check --ignore-missing SHA256SUMS
  cd .. && cp hangar-v0.9.10/setup.sh ./setup.sh && chmod 755 ./setup.sh
  ```

  Then back up and upgrade as steps 2 to 4 below describe, with
  `HANGAR_ROTATE_SECRET_KEY=1` when the key is a template value. Keep a copy of
  the old script only to start a restored `0.1.0` backup.

Read every release's notes from `0.1.1` onwards before such an upgrade; the
paragraph on releases older than `0.9.9` below names the steps that need
action.

**Two migrations.** `ext.0040_checklist_due_date_source` adds the
`due_date_source` column to Workshop checklist subtasks (`system` or
`manual`). Subtasks that have no due date yet become `system`, the ones the
checklist fills in; subtasks with a date stay `manual`, so no existing date
moves. `ext.0041_checklist_due_date_source_db_default` gives the column the
database default `manual` and rewrites no row, so code that leaves the column
out of its inserts, as `0.9.9` does, keeps working. Both run in seconds and
need no downtime beyond the upgrade itself. The migrations lockfile records
them. There is no `db` or `license` migration.

No background task is added, and no task's arguments change. The work item
activity task takes one new activity type, the schedule history entry; a
`0.9.9` worker given one writes no entry. The daily prune task also marks
expired planner holds as released. The workers need not be stopped before the
API.

The deployment contract changes by one optional setting: `LIVE_BASE_URL`, with
the defaults of upgrade note 6, listed (commented) in the Compose and
all-in-one `variables.env`. Nothing else is added to `plane.env`, and the
services and the installers' questions are unchanged; the installers' message
about a template `SECRET_KEY` no longer says that calendar selections are
lost. The Compose file changes as it does in every release: its header names
`v0.9.10`, and it pins the Hangar images to this release's digests. The
Helm chart's templates, schema, values and Secrets are those of `0.9.9`; only
its version, its image digests and its README change. The chart already set
`LIVE_BASE_URL`.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.9`:

- `api` carries the Workshop rules, lifecycle, history, checklist, refusal code,
  project copy and public API changes, the two migrations, the calendar picker
  fix, the write-origin check, the email task log line and the migrations
  lockfile (the Celery workers, the scheduler and the migrator run the `api`
  image);
- `web` carries the Workshop Planner and sessions widget changes, the
  planner's controls, accessible names and command palette entry, the build
  identity dialog and the translations. The in-app release notes name this
  release;
- `space` carries parse5 8.1.1 and the translations, and `admin` the
  translations;
- `live` is rebuilt with the shared packages, and the `proxy` code is
  unchanged;
- the all-in-one image bundles all of these and sets `LIVE_BASE_URL`.

Upgrade from `0.9.9` or `0.9.10-rc.1`, after reading the upgrade notes above.
From `0.9.10-rc.1` the upgrade runs no migration and changes only the images
and the version. The installers pick `0.9.10` on their own as the latest
stable release, but the `0.9.9` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.10`, verifies it and changes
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
   `0.9.10`, the latest stable release.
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

Use the `v0.9.10` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.10`; the values need no
change, the migrations run as in every release, and the workers need not be
stopped first. Upgrading from a
release older than `0.9.9`, including `0.9.9-rc.1`, also brings what the
[`0.9.9` notes](hangar-v0.9.9.md) and the releases before it describe; read
them first. In particular, `0.9.9` makes `MINIO_ENDPOINT_SSL=1` take effect,
`0.9.8` refuses GitHub, GitLab and Gitea sign-in through a provider that is not
switched on in God Mode, `0.9.7` signs each administrator out of God Mode once
and its chart checks `live.shutdownTimeoutSeconds` against the termination
grace period, the first proof of an account's email address that `0.9.6`
introduced ends the account's earlier sessions and personal API tokens, an
upgrade from `0.9.3` or earlier must check every rate setting against the
first upgrade note of `0.9.4`, an upgrade from `0.8.0` or earlier stops the
workers before the API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe,
and `license.0025` from `0.4.0` turns **Members can invite** off in God Mode.

Product version is `v0.9.10`, Git tag `hangar-v0.9.10`, Helm chart version
`0.9.10`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.10`.

## Known limitations and rollback

**Tested on the release candidate.** `0.9.10-rc.1`, which has this release's
code, passed the stack test and the upgrade rehearsals:

- Compose, `0.9.9` to `0.9.10-rc.1` with the installer: the images matched the
  published digests, the migrator applied `ext.0040` and `ext.0041`,
  `makemigrations --check` reported no changes, and the API and the workers
  had `LIVE_BASE_URL` set. The Workshop checks passed: the conflict window,
  archived and deleted Workshops and their invitations, the guest and trainer
  rules, the schedule history, checklist dates, the default checklist on every
  route, the v1 schedule endpoints, the Workshop search by identifier and the
  plan list paging. The UI checks passed: the confirmations, the Polish
  planner, the phone layout and the command palette entry. Only some of the
  earlier releases' scenarios were run in this pass. The API answered no 5xx,
  and amcheck passed on every btree index. The beat-worker logged three
  `OperationalError` tracebacks while the test harness restarted the database;
  they came from that restart, not from a test. Not tested in this pass: real
  Google Calendar writeback, Swarm, Helm (covered only by the preflight Helm
  end-to-end test) and the all-in-one image.
- A rehearsal on a copy of a `0.1.0` installation with Google Calendar
  capacity on and the template `SECRET_KEY`: the upgrade stopped with the
  template key error and changed nothing, then ran with
  `HANGAR_ROTATE_SECRET_KEY=1` straight from `0.1.0` to `0.9.10-rc.1`. The
  migrator applied only `db.0136`, `ext.0040`, `ext.0041` and
  `license.0025`. The 21 checked tables were unchanged, the Workshop checks
  passed, the calendar picker kept trainers' selections without any rebuild
  step, the build dialog named Plane 1.5.2 (15b99aa0), there were no database
  errors and amcheck passed. Restoring the backup brought the installation
  back to `0.1.0` with identical data. The same checks passed for `0.9.9` to
  `0.9.10-rc.1` on the rehearsal stack.

Visual regression tests cover the Workshop Planner's saved plans, a plan
holding time, the unsaved-changes dialog when switching plans, the "Delete
plan" and "Remove all" confirmations, the planner with no trainers and with
availability failing, the Workshop row in a work item's properties, the
project's Workshops card, and the planner and the sessions widget on a phone.

Known behaviour of the Workshop Planner in this release:

- Choosing a checklist template other than the default when creating a
  Workshop adds it on top of the workspace's default checklist, which every
  creation route now applies; it does not replace it.
- Dates and times in the capacity screens do not follow the app language yet,
  and durations keep the "2h 30m" units in every language.

The known limitations of `0.9.9`, which its
[release notes](hangar-v0.9.9.md#known-limitations-and-rollback) list, still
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

**Rolling back to `0.9.9`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. `ext.0040` and `ext.0041` stay applied: the `due_date_source`
column has the database default `manual`, so the `0.9.9` code, which does not
know the column, keeps adding checklist subtasks. On Compose run
`HANGAR_RELEASE=v0.9.9 ./setup.sh upgrade` and then `./setup.sh start`; on Swarm
run `HANGAR_RELEASE=v0.9.9 ./swarm.sh upgrade`; name the `v0.9.9` all-in-one
image, because the `stable` tag now points to `0.9.10`; on Kubernetes run `helm
upgrade` with `--version 0.9.9`. The release check in this release's script
never refuses an older release, so it does not stand in the way of a rollback.

A rollback changes no other data. Schedule history entries stay stored; the
`0.9.9` web app does not show them, and they show again after a later
upgrade. Invitations the reconciler withdrew or sent again stay as they are,
and Workshops that a project copy turned into Tasks stay Tasks.

Rolling back brings back:

- Workshops created or retyped in the app without an active-trainer assignee,
  intake and draft routes without the Workshop rules, and the planner
  scheduling a trainer who cannot hold work in the project;
- archived and deleted Workshops that keep taking trainer time and keep their
  invitations, and the shorter conflict window;
- the schedule endpoint without the guest rule, the planner page for guests,
  and the Workshop search over every project by name only;
- the default checklist on app creation only, and checklist dates that a
  reschedule moves only while they are empty;
- no Workshop schedule in the public API, schedule refusals without `code`
  and `params`, planner bookings without a history entry, and project copies
  that keep the Workshop type without a trainer;
- the calendar picker without marks after a `SECRET_KEY` rotation, the build
  identity dialog with 917b23a6, the Live origin among the allowed write
  origins, and an API image without `migrations_lockfile.txt`;
- the `0.9.9` web app: no confirmation for "Remove all" and "Delete plan",
  generic save errors, the planner in UTC, the Workshop Planner largely in
  English, no "Go to Workshop planner" in the command palette, and the earlier
  translations;
- on Compose, Swarm and the all-in-one image, no `LIVE_BASE_URL` unless
  `plane.env` sets it, so duplicated pages and copied work items again keep
  their descriptions unconverted. Copies made on this release keep theirs.

Rolling back further, to `0.9.8`, works as the
[`0.9.9` notes](hangar-v0.9.9.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`,
`0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`,
`0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not
supported, because they are superseded.
