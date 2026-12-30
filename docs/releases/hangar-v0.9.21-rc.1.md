## Security and privacy

`0.9.21` repairs the menus and dates of a work item that is opened beside a list: pressing them
could close the work item, and a chosen date was not saved. Escape no longer closes the work
item dialog, and on phones messages no longer cover its buttons. These notes cover everything it
brings compared with `0.9.20`. It is a release candidate: use it for tests. The current stable
release is `0.9.20`.

Permissions and the ways to sign in do not change.

## Migrations and compatibility

**Menus and dates no longer close a work item opened beside a list.** A click on a work item in
a list or on a board opens it in a panel over the page (the peek). In that panel, a press in
some menus and in the calendars counted as a press outside it. The panel closed, and nothing
else happened.

- **Dates were not saved.** Choosing a start or due date closed the panel, and the date was lost
  without a message. If you set dates this way, check them. Older releases have the same fault
  in their code, but were not tested for this.
- The same happened to **Create new** and **Add existing** under "Add sub-work item", to
  relations, to the "..." menus of links, of the parent and of sub-work items, to the display
  options and filters of sub-work items, to the activity filter, to the menu of a comment, to
  the progress of sub-work items, to the versions of a description and to the dialog that logs
  time. Only a press exactly on an icon worked.
- On an older release, open the work item on its own page, or choose with the arrow keys and
  Enter.

**Escape keeps the work item dialog open.** Escape closed the dialog when nothing in it had the
focus, for example after a menu had closed or after a click on an empty part of it. Changes to
an existing work item or a draft were then lost without a question, and so were custom
properties of a new one. Now Escape leaves the dialog open wherever the focus is
([#861](https://github.com/szymczag/hangar/issues/861)).

**On phones, messages appear at the top of the screen.** A message with two or more lines
covered **Save** and **Discard** in a tall dialog, such as that of a Workshop. Over a dialog,
messages now start at the upper edge of the screen; on a page they start below its header
([#854](https://github.com/szymczag/hangar/issues/854)).

What behaves differently now:

- Escape no longer closes a work item dialog in which nothing was entered either. Close it with
  **Discard**.
- While a dialog is open, Escape no longer closes the work item panel behind it. A message on
  the screen does not count as a dialog.
- A press beside the dialog that logs time closes only the dialog. Before, it closed the work
  item panel too.
- A press on an icon anywhere outside the panel closes the panel, as a press beside the icon
  does. Before, it stayed open. Examples are an icon on another card or in the sidebar, the X of
  the maintenance bar and the status icon of a message. The X of a message leaves the panel
  open.
- The new place of messages applies to screens narrower than 640 pixels or lower than 480
  pixels, so also to a phone held sideways and to a low window on a desktop. It applies to
  published boards and God Mode too. Several messages open downwards. A longer message covers
  the title of an open dialog while it is shown. On larger screens nothing changes.
- While the maintenance bar is shown, a message on a page covers the page header in browsers
  that do not support CSS anchor positioning.

Read this before you upgrade:

1. **From `0.9.20`, no migration runs.** A release older than `0.9.20` does not have migration
   `db.0137` yet. Coming from there, it runs during this upgrade: read the
   [`0.9.20` notes](hangar-v0.9.20.md#migrations-and-compatibility) first, back up, and let the
   backup finish before you upgrade.
2. **Reload open tabs after the upgrade.** A tab that was opened before keeps the old behaviour.

This release adds no migration, no setting and no background task, and the API does not change.
The chart's values, templates and Secrets are those of `0.9.20`.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so every
image digest changes. Of the application code, `web` changes, and `admin` and `space` change
only in where messages appear on phones. The `api` image, which the workers use too, and `live`
are only rebuilt. The all-in-one image bundles all of them.

Upgrade from `0.9.20`. This is a release candidate, so the installers do not pick it on
their own, and the `0.9.20` script refuses a newer release than its own. On Compose and
Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.21-rc.1 ./setup.sh update-script`. It downloads and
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
3. Let running exports finish: a task that is already running is cut off. Then run
   `HANGAR_RELEASE=v0.9.21-rc.1 ./setup.sh upgrade`, as the owner of `plane-app/` or
   as root.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `HANGAR_RELEASE=<release> ./setup.sh update-script`
   (or plain `./setup.sh update-script` for the latest stable release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you
   what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5. If you
saved the Swarm script as `setup.sh`, as the install guide does, run it under
that name wherever these notes say `./swarm.sh`.

Use the `v0.9.21-rc.1` all-in-one image, or on Kubernetes run `helm upgrade` with
`--version 0.9.21-rc.1`. The values need no change.

On Compose, background tasks that wait are kept, as described in the
[`0.9.17` notes](hangar-v0.9.17.md). Upgrading from a release older than `0.9.20`, including
its candidate, also brings what the notes of the releases before it describe; read them
first, beginning with the [`0.9.20` notes](hangar-v0.9.20.md).

Product version is `v0.9.21-rc.1`, Git tag `hangar-v0.9.21-rc.1`, Helm chart
version `0.9.21-rc.1`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.21-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.21`. `0.9.20` stays the current stable release,
and the installers and the all-in-one `stable` tag keep choosing it unless you name this
release.

**Tested so far.** Each change was tested on its own.

- **Menus and dates.** Automated tests cover the text, the empty part and the icon of a menu
  entry, a popover, and presses on the board, another card, the sidebar and beside an open menu.
  Browser tests use real mouse presses for both entries of "Add sub-work item" and check that a
  chosen date is saved while the panel stays open. By hand, every menu named above was tried in
  Chromium, with the panel at the side, in the middle and on the full screen. A start date, a
  due date and the date of a sub-work item reached the database.
- **Escape.** Automated tests press it with nothing focused in a new work item, an edit, a copy
  and a draft, and in the panel while a message is shown. Browser tests cover an edit, and a
  copy opened from the panel.
- **Messages on phones.** Browser tests at 390 pixels of width press **Save** and **Discard**
  while the message of a failed Workshop is shown, **Save** with three messages open, and the
  buttons of a page header, also with the maintenance bar. The failed save was also tested on a
  phone screen held sideways, 844 by 390 pixels.

**Not tested yet:** all changes together on a complete installation; the upgrade from `0.9.20`
and the rollback to it, on Compose, Swarm, Kubernetes and the all-in-one image; and Firefox,
Safari and real phones.

Limits of saving again after a lost answer:

- Both attempts have to reach a version that knows about it, so it does not work across an
  upgrade from a release older than `0.9.20` or a rollback to one.
- The warnings of the lost answer, about people who were left out, are not repeated.
- If RabbitMQ was down at the first attempt, the work item is saved without its history,
  webhooks and notifications, and the second attempt does not send them either.
- If you change the trainer of a new Workshop between the attempts and enter no assignee, the
  first trainer stays assigned.
- If you change the project in the dialog after a lost answer, a work item is created in the
  other project too.
- If you press **Discard** after a lost answer, the work item that the server saved stays.
  Delete it if you do not need it.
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

- **Discard** closes the dialog of an existing work item or a draft without a question, and the
  changes are lost.
- In the dialog of a new work item, a title that is pasted after another field was changed can
  be lost: **Discard** then closes the dialog without offering to save a draft. With a title
  typed on the keyboard, it asks.
- In the separate dialog that creates an intake work item, Escape closes the dialog without a
  question, and what was entered is lost.
- On some larger screens, such as 1024 by 768 or 1366 by 650 pixels, a message can still cover
  **Save** in a tall dialog until it goes away or is closed with its X.
- If somebody opens the home page for the first time in two tabs at the same moment, its widgets
  can be saved in a wrong order ([#868](https://github.com/szymczag/hangar/issues/868)).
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
  log quickly, as on `0.9.20`.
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
  as on `0.9.20`; the edit is stored.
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

**Rolling back to `0.9.20`** needs no schema change, no restore of a backup, no worker stop and
no change to the values or `plane.env`. Sign-in codes keep working, and the queue need not be
drained. What changes back:

- Menus and calendars can close a work item opened beside a list again, and a date chosen there
  is not saved.
- Escape can close the work item dialog again, with what is not saved.
- On phones, messages appear at the bottom again and can cover **Save** and **Discard**.

To go back:

- **Compose:** run `HANGAR_RELEASE=v0.9.20 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.20 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.20`.
- **All-in-one image:** use the `v0.9.20` image, which the `stable` tag still points to.

The release check in this release's script never refuses an older release. What the [`0.9.20`
notes](hangar-v0.9.20.md#known-limitations-and-rollback) say about rolling back further still
holds, because this release has the same database:

- **To `0.9.19`:** it runs on the database that migration `db.0137` has changed. Leave the
  migration applied and do not restore a backup. What `0.9.20` brought is then missing again.
- **To a release older than `0.9.19`:** not tested on that database. If you need it, try it on a
  copy of your database first, or restore the backup you made before `db.0137` ran.

The release candidate of `0.9.20` is superseded and is not a rollback target.
