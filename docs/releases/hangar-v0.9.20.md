## Security and privacy

`0.9.20` creates a work item only once when the answer to the first **Save** is lost, and
shows the work items of archived cycles and modules in columns of their own. The edit dialog
stays open when its work item leaves the list. These notes cover everything it brings compared
with `0.9.19`. It changes the database: one migration runs during the upgrade, see below. It has
the code of its release candidate, `0.9.20-rc.1`.

Permissions and the ways to sign in do not change.

## Migrations and compatibility

**Saving again after a lost answer creates no second work item.** When the connection breaks
after the server has saved a new work item, the dialog shows an error and stays open. Until
now, **Save** then created a second work item, with a second checklist and second copies of
the sub-work items. Now the server recognises the repeated request and the dialog continues
with the work item that exists ([#838](https://github.com/szymczag/hangar/issues/838)).

- What you changed in the form between the attempts is saved as an edit of that work item, and
  so are its cycle and modules.
- The checklist and the choice of copied sub-work items count only when a work item is
  created. If you changed them in between, a warning says that they stay as they were.
- If somebody deleted or archived the work item in the meantime, a message says so, and the
  next **Save** creates a new one.
- This holds for the work item dialog. Drafts and the quick add line work as before.

[Repeating a create](../copying-work-items.md#repeating-a-create) describes the details.

**Archived cycles and modules have their own column.** Lists and boards grouped by cycle or
module left out work items that are only in an archived one, although the total counted them.
They now show a column, or a row of sub-groups, marked "Archived"
([#848](https://github.com/szymczag/hangar/issues/848)).

- An archived cycle or module without work items on the page gets no column.
- The column is read only: nothing can be created in it, and no work item can be dragged into
  it or out of it.
- Editing or deleting a work item in such a column keeps the page right: it stays in its column
  after an edit and goes away after a delete.
- Guests have no archive pages, so the columns say only "Cycle" or "Module" to them. A card
  names an archived module "Module" to them too, where it showed the module's id before.

**The archive names cycles and modules after a reload.** Opened by its address or reloaded, the
page of archived work items left out every work item that is in a cycle or module when it was
grouped by it. If all of them were in one, the page was empty, although the total counted them.
The cards did not name cycles and modules either.

**The edit dialog stays open when its work item leaves the list.** A save can move a work item
out of its list or group, for example when you change its module on the module's page. Until
now, the dialog could disappear with it, together with everything not saved yet, even when the
server then refused the change. Now one dialog above the lists serves the menus of
work items in lists, on boards and on their own page
([#836](https://github.com/szymczag/hangar/issues/836)).

- This holds for **Edit** and **Make a copy**, in lists, on boards and on the page of a work
  item. The lists of sub-work items and relations, and Drafts, keep their own dialogs.
- The dialog stays open when its work item moves to another group, is filtered out or is
  deleted. If a part of the save fails, you can correct it and save again.
- Going to another page, for example with the browser's Back button, closes the dialog, as
  before. A save that was already sent goes on.
- With **Create more**, the work item after a copy starts with an empty description and is
  saved with an empty one. Until now, it was saved with the description of the copied work item.
  After a copy from a list or board, the editor showed that description; after a copy from the
  page of a work item, the editor looked empty
  ([#818](https://github.com/szymczag/hangar/issues/818)).
- The dialogs that ask before deleting or archiving work as before. They can still disappear
  when something else removes the work item from the list.

Read this before you upgrade:

1. **Back up first: this release changes the database.** Migration `db.0137` adds an empty
   column, `create_key`, and a unique index to the table `issue_sequences`. It changes no
   existing row. It runs on its own during the upgrade:
   - On **Compose** and **Swarm**, the `migrator` service runs it at the start. The API and
     the workers wait until it is done.
   - In the **all-in-one image**, the migrator runs it when the container starts, and the API
     and the workers wait too.
   - On **Kubernetes**, the migration Job of the release runs it while the Pods of the previous
     release still serve requests. The new Pods wait.
2. **Do not run long database work at the same time.** The migration needs the table for itself
   for a moment. In a test with about 1 million rows and constant traffic, the longest wait of
   a request was 184 ms. But a transaction that stays open on this table, such as that of a
   running `pg_dump`, holds the migration up, and creating work items then waits as well. Each
   waiting request holds a database connection, and an API process has 20 of them by default.
   So if the wait is long, other pages fail too, until the transaction ends. This matters on
   **Kubernetes**, where the previous release keeps serving during the migration; on Compose
   and Swarm nobody is served then. It was tested with a lock on the same table, not with the
   migration itself. Let a backup finish before you upgrade.
3. **Reload open tabs after the upgrade.** A tab that was opened on `0.9.19` still creates a
   second work item when an answer is lost.

One migration, `db.0137_issue_sequence_create_key`; no `ext` and no license migration. `0.9.19`
runs on the migrated database, so a rollback does not reverse it, see below. This release adds
no setting and no background task, and the chart's values, templates and Secrets are those of
`0.9.19`.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so every
image digest changes. Of the application code, `api` and `web` change; the workers and the
migrator use the `api` image, and `space`, `admin` and `live` only get rebuilt shared packages.
The all-in-one image bundles all of them.

Upgrade from `0.9.19` or `0.9.20-rc.1`. The installers pick `0.9.20` on their own
as the latest stable release, but an older script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.20`, verifies it and changes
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
3. Let running exports finish: a task that is already running is cut off. Then run
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.20`, the
   latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. The migration runs with this start. On Swarm, the upgrade
   removes the stack and deploys it again itself, and the migration runs then.
5. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you
   what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5. If you
saved the Swarm script as `setup.sh`, as the install guide does, run it under
that name wherever these notes say `./swarm.sh`.

Use the `v0.9.20` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.20`. The values need no change.

From `0.9.20-rc.1`, only the release notes, the in-app release notes and the guides change. The
migration has already run there, so points 1 and 2 under "Read this before you upgrade" do not
apply.

On Compose, background tasks that wait are kept, as described in the
[`0.9.17` notes](hangar-v0.9.17.md). Upgrading from a release older than `0.9.19`, including
its candidate, also brings what the notes of the releases before it describe; read them
first, beginning with the [`0.9.19` notes](hangar-v0.9.19.md).

Product version is `v0.9.20`, Git tag `hangar-v0.9.20`, Helm chart
version `0.9.20`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.20`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.20-rc.1`, which has this release's code,
was tested on one complete Compose installation with 16 cores, one API process and synthetic
data. It ran with Podman and podman-compose, not with Docker, and the browser was Chromium.

- **Upgrade and rollback.** With `setup.sh`, the installation went from `0.9.19` to the
  candidate three times and back to `0.9.19` twice. The migration ran in the first upgrade and
  not again in the second; for the third it had been reversed. The containers ran the published
  images, and in `plane.env` only `APP_RELEASE` changed. From the start of the command until
  Hangar was ready, it took 56 to 70 seconds, and 125 in the third upgrade, which had to wait
  for a `pg_dump`. The data was the same before and after each step, apart from what Hangar
  itself updates at a start and, once, entries in the log of email notifications.
- **Codes.** Sign-in codes and codes for a changed address that were requested before the second
  and third upgrade and the second rollback still worked afterwards. The first upgrade and
  rollback were not checked for this.
- **The migration while a `pg_dump` runs.** On Compose, the migration waited for the dump, and
  the start took 110 seconds instead of 55. In a second test, `0.9.19` kept serving during the
  migration, as on Kubernetes, with a dump open for 36 seconds: all 80 new work items were
  saved, 26 of them had to wait, for up to 26 seconds, and lists stayed as fast as before.
  With the table locked for 60 seconds, 30 of 75 creates and 30 of 75 lists failed.
- **`0.9.19` on the migrated database** gave the same results as before the migration, in the
  regression scripts, the grouped lists and the response times. On a development setup, 882 of
  its API tests ran on a migrated database, and all passed.
- **Saving again after a lost answer.** 17 checks of the API and 23 cases in the browser, 6 of
  them at phone width: repeated once and twice, with changes in between, with up to 12 requests
  at once, for a Workshop with a checklist and for a copy with 30 sub-work items. No second
  work item, checklist or set of sub-work items was made. In the browser, the same steps on
  `0.9.19` made two or three work items where they were tried there.
- **The edit and copy dialog.** 11 edits in which the work item left its place, was deleted or
  could not be saved completely, and 15 copies from a list, a board and the page of a work item.
  The dialog stayed open with what was typed, and a second save completed it. For a work item
  that somebody had deleted, it says "Issue not found".
- **Archived cycles and modules.** As administrator, member and guest, every column and number
  in lists, boards and sub-groups matched the database. Nothing could be created in these
  columns or dragged into or out of them.
- **Grouped lists and speed.** 48 grouped lists and 49 filters matched the database. The lists
  and boards measured took as long as on `0.9.19`.
- **Regression scripts.** 163 checks passed and 5 failed, the same five as on `0.9.19`. Three
  concern live collaboration and two published pages; the
  [`0.9.18` notes](hangar-v0.9.18.md#known-limitations-and-rollback) name them. Separate checks
  of the interface, a public board, uploads and an export passed.

**On Kubernetes**, images and the chart built from the code of the candidate passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the network
rules, upgrades to the same chart with a changed value and uninstalls it.

The figures in these notes come from tests on shared machines. They are measurements, not a
promise: yours depend on your data and hardware.

**Not tested yet:** Docker, Swarm and a running all-in-one image; on Kubernetes, the upgrade
from `0.9.19` with its migration and the rollback to it; a `pg_dump` that lasts minutes while
people work, and the migration on a much larger table; an upgrade while tasks other than codes
wait; a rollback to a release older than `0.9.19`; a complete restore of an installation with
its files, RabbitMQ and Valkey; a real Google Calendar; published boards with archived cycles or
modules; Firefox, Safari, real phones and a screen reader; load from many people at once; and,
from the limits below, RabbitMQ down during a create, and a changed trainer or project between
two attempts.

Limits of saving again after a lost answer:

- Both attempts have to reach a version that knows about it, so it does not work across an
  upgrade from `0.9.19` or a rollback to it.
- The warnings of the lost answer, about people who were left out, are not repeated.
- If RabbitMQ was down at the first attempt, the work item is saved without its history,
  webhooks and notifications, and the second attempt does not send them either.
- If you change the trainer of a new Workshop between the attempts and enter no assignee, the
  first trainer stays assigned.
- If you change the project in the dialog after a lost answer, a work item is created in the
  other project too.
- If you press **Discard** after a lost answer, the work item that the server saved stays, as on
  `0.9.19`. Delete it if you do not need it.
- When two repeated requests arrive at the same moment, PostgreSQL logs a `duplicate key` error
  for `issue_sequence_create_key_uidx`. It is expected and harmless.

Limits of copies and checklists, as in `0.9.18`:

- A copy stays in the same project, includes one level of sub-work items and at most 100 of
  them. One person can make 30 such copies an hour. Copies without sub-work items are not
  counted.
- One copy stores at most 50 image files. A work item whose images would exceed that number
  keeps showing the files of the original.
- An image pasted into the dialog of a copy with sub-work items is stored twice.
- There is no button yet to add a checklist to an existing Workshop or to change its
  checklist.
- A Workshop that is copied with its sub-work items gets no checklist, and neither does a
  copied sub-work item that is itself a Workshop.

Known problems, not new in this release:

- On a phone, an error message can cover **Save** and **Discard** in a tall dialog, such as
  that of a Workshop, until it goes away or is closed with its X
  ([#854](https://github.com/szymczag/hangar/issues/854)).
- Escape closes the dialog of a work item without a question, and what is not saved is lost,
  when nothing in the dialog has the focus, for example after a click on an empty part of it
  ([#861](https://github.com/szymczag/hangar/issues/861)).
- The side panel of a module shows the raw text `module.details_drawer.progress.done` in place
  of the number of finished work items ([#863](https://github.com/szymczag/hangar/issues/863)).
- Choosing **Save to Drafts** while a new work item is still being saved leaves a draft beside
  it. Nothing is lost; delete the draft.
- On lists and boards grouped by module, the total beside the title is off by one after a work
  item gains or loses one of several modules, or changes its state while it is shown in two
  rows of sub-groups. The counts of the columns are right, and so is the total after a reload
  ([#858](https://github.com/szymczag/hangar/issues/858)).
- A guest who opens the page of archived work items by its address sees loading rows that never
  end. Guests have no access to this page and no link to it
  ([#859](https://github.com/szymczag/hangar/issues/859)).
- Lists and boards grouped or sub-grouped by assignee do not show a work item that is assigned
  only to a former member of the project, also not under "None". The total counts it. Without
  this grouping it is listed ([#849](https://github.com/szymczag/hangar/issues/849)).
- A work item that is added to two cycles at the same moment can end up in both. Transferring
  the work items of one of these cycles to the other is then refused. Remove the work item
  from one of the two ([#839](https://github.com/szymczag/hangar/issues/839)).
- A checklist notification stays under **Assigned to me** in the inbox after the person is no
  longer assigned to the tasks ([#827](https://github.com/szymczag/hangar/issues/827)).
- In the order menu of sub-work items, **Start date** ascending has no effect
  ([#826](https://github.com/szymczag/hangar/issues/826)).
- **Make a copy** leaves the custom properties of the copied work item itself empty
  ([#816](https://github.com/szymczag/hangar/issues/816)). Those of its sub-work items are
  copied.
- A copy made without sub-work items keeps showing the image files of the original. They
  stop loading when the original is deleted
  ([#815](https://github.com/szymczag/hangar/issues/815)).
- A renamed or deleted label can keep its old name in lists of the whole workspace for up to
  two hours ([#812](https://github.com/szymczag/hangar/issues/812)).
- `manage.py clear_cache --key` without a value empties the whole cache
  ([#813](https://github.com/szymczag/hangar/issues/813)).
- In WebKit, and so possibly in Safari, Refresh may not bring back a part of the page that
  could not be loaded. If the message comes back after Refresh, open the page in a new tab
  ([#808](https://github.com/szymczag/hangar/issues/808)).
- The first work item opened beside a list still needs a small download
  ([#809](https://github.com/szymczag/hangar/issues/809)).
- Opening a project by its link can show "Project not found" while the user's role is
  still loading, for example on a slow connection. The project opens by itself as soon as
  the role is known ([#790](https://github.com/szymczag/hangar/issues/790)).
- `./setup.sh upgrade` removes lines from `plane.env` that the release's template does not
  list, such as `EMAIL_SMTP_TIMEOUT_SECONDS` or `TODOIST_IMPORT_WORKER_CONCURRENCY`. Their
  defaults then apply. The old file stays as `plane.env.bak`; add the lines again before
  the start ([#795](https://github.com/szymczag/hangar/issues/795)).
- An unencrypted email with an analytics export, and the unencrypted notice that a webhook
  was turned off, are lost if the mail server cannot be reached when Hangar sends them.
  Start the export again, and look in the workspace settings for webhooks that are off
  ([#801](https://github.com/szymczag/hangar/issues/801)).
- The test email in God Mode reports success when `EMAIL_DELIVERY_V2_ENABLED=1` and the
  mail server refuses the email for good. Check that it arrives
  ([#806](https://github.com/szymczag/hangar/issues/806)).
- In a tab older than an upgrade, typing a new password can reload the page and clear the
  form. If the password check cannot be loaded for another reason, it fails until the page
  is reloaded. Reload the tab before you change a password after an upgrade
  ([#804](https://github.com/szymczag/hangar/issues/804)).
- If the file of a page stays missing, for example because a cache or proxy keeps serving an
  old `index.html`, or because the file is missing on the server, the browser reloads that
  page again and again. Clear that cache or restore the file
  ([#805](https://github.com/szymczag/hangar/issues/805)).
- Stickies cannot be reordered by dragging
  ([#798](https://github.com/szymczag/hangar/issues/798)).
- "Mark all as read" can also mark notifications that the active filter or tab
  does not show ([#755](https://github.com/szymczag/hangar/issues/755)).
- Analytics, profile statistics, drafts and the intake list still count a work
  item once per matching filter value
  ([#757](https://github.com/szymczag/hangar/issues/757)).
- Archived and cycle lists fail when grouped by creator or start date
  ([#758](https://github.com/szymczag/hangar/issues/758)).
- Analytics and their export fail for scripts that split a chart by label, module or cycle and
  filter by the same one. The web app does not send this
  ([#852](https://github.com/szymczag/hangar/issues/852)).
- Published boards and God Mode show an endless loading spinner when the request
  for the instance settings fails; reload the page
  ([#760](https://github.com/szymczag/hangar/issues/760)).
- Removing a mention from an epic is not recorded, so adding it again notifies
  nobody and the "mentions" filter keeps finding the epic
  ([#770](https://github.com/szymczag/hangar/issues/770)).
- Assignees of a work item created through the public API are not notified.
  Somebody assigned and mentioned in one request is told only about the mention
  ([#772](https://github.com/szymczag/hangar/issues/772)).
- A Google Calendar event of a workshop that could not be written 100 times is tried
  again every minute instead of every six hours. That takes about 22 days of failures,
  and an edit of the workshop starts over
  ([#777](https://github.com/szymczag/hangar/issues/777)).
- If somebody joins a project at the moment their account is deactivated, that project
  membership can stay active. It matters only if the account and the workspace
  membership are both restored later
  ([#774](https://github.com/szymczag/hangar/issues/774)).

Known behaviour in this release:

- If the virtual host is removed from RabbitMQ while the workers run, each worker fills its
  log quickly, as on `0.9.19`.
- With `EMAIL_DELIVERY_V2_ENABLED=0`, a work item notification is tried again when the
  answer of the mail server is lost, and can then arrive twice.
- Copying a project notifies nobody about mentions, but the first edit of the
  description of a copied epic then notifies everybody it mentions.
- With one API process, many edits at the same time still slow down other
  requests. The [`0.9.14` notes](hangar-v0.9.14.md) describe how to run a second
  one.
- Requests that use a connection at the moment the database restarts can fail.
- Somebody who opens an invitation link signed out and presses Accept or Ignore is
  sent to sign in and then back to the invitation. They have to press Accept or
  Ignore a second time.
- While RabbitMQ is down, opening or editing a work item answers with an error,
  as on `0.9.19`; the edit is stored.
- While RabbitMQ is down, inviting or resending answers with an error. The
  invitation is stored but no email is sent, and after a resend the earlier link
  no longer works. Once RabbitMQ is back, resend a workspace invitation; withdraw
  a project invitation and invite the address again.
- A tab left open across the upgrade may reload once when you open a page. The
  click then has to be repeated.
- If the connection breaks while the editor or a chart is loading, that part stays away
  until the page is reloaded, also when the connection is back. The message in its place
  says so. In WebKit, a reload may not be enough, see above.
- The separate epics endpoint (`/epics/<id>/`) takes no lock, as before, so of
  two edits of one Epic at the same moment one can be lost.

In the Workshop Planner, durations keep the "2h 30m" units in every language. The known
limitations of `0.9.9`, which the `0.9.10`
[release notes](hangar-v0.9.10.md#known-limitations-and-rollback) repeat, still apply:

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
- The all-in-one image's `plane.env` does not list `ISSUE_EXPORT_RATE_LIMIT` or
  `ISSUE_COPY_RATE_LIMIT`, so `-e` applies them, and it sets `UNBOUND_IMAGE_SWEEP=dry-run`
  in its own `/app/plane.env`, which it exports over the container environment, so `-e`
  cannot change the sweep; mount your own `/app/plane.env` to set it. The same holds for
  `MINIO_ENDPOINT_SSL`.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.19`** needs no schema change, no restore of a backup, no worker stop and
no change to the values or `plane.env`. Migration `db.0137` stays applied: `0.9.19` does not
know the new column and leaves it empty. Do not reverse the migration; that would only delete
the stored keys. When you upgrade again later, it does not run a second time. Sign-in codes
keep working, and the queue need not be drained. What changes back:

- Saving again after a lost answer creates a second work item again.
- Work items that are only in an archived cycle or module are missing again in lists grouped by
  it. They are not lost: without this grouping they are listed.
- After a reload, the archive no longer names cycles and modules.
- The edit dialog can disappear again, with what is not saved yet, when a save moves its work
  item out of the list or group.
- With **Create more**, the work item after a copy is saved with the description of the copied
  one again. After a copy from the page of a work item, the editor looks empty nevertheless.

To go back:

- **Compose:** run `HANGAR_RELEASE=v0.9.19 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.19 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.19`.
- **All-in-one image:** name the `v0.9.19` image, because the `stable` tag now points to
  `0.9.20`.

The release check in this release's script never refuses an older release. Rolling back
further, to a release older than `0.9.19`, is not tested on the database that `db.0137` has
migrated. The [`0.9.19` notes](hangar-v0.9.19.md#known-limitations-and-rollback) describe such a
rollback without this migration. If you need one, try it on a copy of your database first, or
restore the backup you made before the upgrade. The release candidates of `0.9.19`
and `0.9.20` are superseded and are not rollback targets.
