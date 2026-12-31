## Security and privacy

`0.9.23` updates a library of live collaboration that had four known vulnerabilities. It also
repairs the menus and dates of a work item that is opened beside a list: pressing them could
close the work item, and a chosen date was not saved. Escape no longer closes the work item
dialog, and on phones messages no longer cover its buttons. These notes cover everything it
brings compared with `0.9.20`. It has the code of its release candidate, `0.9.23-rc.1`.

`0.9.21` and `0.9.22` were tagged but never published, because the container registry refused
their `live` image. Do not install them and do not use their image tags. This release has all
their changes.

**Live collaboration gets four security fixes.** The library `ws`, which carries the connections
of live collaboration, had four vulnerabilities rated high: CVE-2026-162250, CVE-2026-162251,
CVE-2026-162252 and CVE-2026-162253. Specially made messages could keep a server busy, fill its
memory or stop it. The `live` image now has `ws` 8.23.4 and 7.5.16. The `space` image also
contains the library and has 8.23.4 ([#876](https://github.com/szymczag/hangar/issues/876)).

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
only in where messages appear on phones. The `live` and `space` images get the newer `ws`. The
`api` image, which the workers use too, is only rebuilt. The all-in-one image bundles all of
them.

When the registry refuses an image or the chart during a publication, the release workflow now
tries again, up to five times in all. This changes nothing in an installation.

Upgrade from `0.9.20`, `0.9.21-rc.1` or `0.9.23-rc.1`. The installers pick `0.9.23` on their own
as the latest stable release, but an older script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.23`, verifies it and changes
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
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.23`, the
   latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you
   what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5. If you
saved the Swarm script as `setup.sh`, as the install guide does, run it under
that name wherever these notes say `./swarm.sh`.

Use the `v0.9.23` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.23`. The values need no change.

From `0.9.23-rc.1`, only the release notes, the in-app release notes and the guides change. From
`0.9.21-rc.1`, the `ws` library in the `live` and `space` images changes too.

On Compose, background tasks that wait are kept, as described in the
[`0.9.17` notes](hangar-v0.9.17.md). Upgrading from a release older than `0.9.20`, including
its candidate, also brings what the notes of the releases before it describe; read them
first, beginning with the [`0.9.20` notes](hangar-v0.9.20.md).

Product version is `v0.9.23`, Git tag `hangar-v0.9.23`, Helm chart
version `0.9.23`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.23`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.23-rc.1`, which has this release's code,
was tested on the complete Compose installation that the next part describes, again with Podman
and Chromium.

- **Upgrade and rollback.** With `setup.sh`, the installation went from `0.9.21-rc.1` to the
  candidate, and twice from the candidate back to `0.9.20` and up again. No migration ran, the
  containers ran the published images, and in `plane.env` only `APP_RELEASE` changed. From the
  start of the command until Hangar was ready, an upgrade took 58 to 62 seconds and a rollback
  54 and 56 seconds. In the first four steps no row disappeared, and what differed came from the
  start, the scheduler and the tests themselves. After the last upgrade, each table was compared
  only as a whole. The upgrades from `0.9.20` used the newer script that a rollback leaves in
  place; replacing the original script of `0.9.20` was tested separately.
- **After each step**, an edit gave its history, notification and email, and an export was
  completed. Its webhook was checked after every step but the first, and arrived. Sign-in codes
  and codes for a changed address that were requested before a step still worked after it.
- **Live collaboration.** The same 24 checks passed on the candidate, on `0.9.21-rc.1` and on
  `0.9.20`. In four browsers with three accounts, an edit reached the others in 4 to 6
  milliseconds, and with three people typing at the same moment no character was lost. After a
  cut connection and after a restart of the live server, the editors were together again in
  about 6 seconds, without a reload.
- **Open pages.** Pages open in the editor stayed usable across the upgrade and the rollback.
  Text typed while Hangar was down arrived 3 to 4 seconds after it was back, without a reload.
- **Pages closed as too large or nested too deeply.** Reducing the content alone saved nothing
  in the open tab. Ctrl+S saved it after about a second, and later edits were then saved on
  their own after 30 seconds. A reload brought live collaboration back.
- **Load, memory and CPU.** With 60 connected editors for five minutes and with 120 for two
  minutes, no edit was missing in the editors or in the database. With 60, the live server used
  11.2 percent of one core and 222 MB of memory in the median, 257 MB at most; on `0.9.20` it
  was 10.6 percent, 223 MB and 246 MB. With 120, it was 27.5 percent and 231 MB, compared with
  27.6 percent and 231 MB.
- **Published boards.** Votes, reactions and comments of signed-in people were stored, and the
  vote of a visitor without an account was refused.
- **Menus, dates and messages.** 25 checks in the panel of a work item passed, on the board, in
  lists, calendars and Gantt charts and by simulated touch, and so did 8 checks of messages at
  390 by 844 pixels.
- **Closing the panel.** 36 presses outside it did the same as on `0.9.21-rc.1`.
- **Escape.** In a new work item, an edit, a copy, a draft, a Workshop, two dialogs over the
  panel and the edit of a comment, Escape did what it should.
- **Grouped lists and speed.** 48 grouped lists matched the database. The response times are
  those of `0.9.20`.
- **Regression scripts.** 164 checks passed and 5 failed, the same five as on `0.9.21-rc.1`.

**Tested on the earlier candidate.** The published `0.9.21-rc.1` has the code of this release
except the newer `ws`. It was tested on a complete Compose installation with 16 cores, one API
process and synthetic data. It ran with Podman and podman-compose, not with Docker, and the
browser was Chromium.

- **Upgrade and rollback.** With `setup.sh`, the installation went from `0.9.20` to the
  candidate, back to `0.9.20` and to the candidate again. No migration ran, the containers ran
  the published images, and in `plane.env` only `APP_RELEASE` changed. From the start of the
  command until Hangar was ready, it took 56 to 57 seconds. The data was the same before and
  after each step, apart from what Hangar itself updates at a start and, in the rollback,
  entries in the log of email notifications.
- **After each step**, an edit gave its history, notification, webhook and email, and an export
  was completed. Sign-in codes requested before a step still worked after it. Codes for a
  changed address were checked only in the second upgrade, and worked there.
- **From an older release.** A small installation of an older `0.9` release was upgraded
  directly to the candidate. Migration `db.0137` ran once, and the work items, comments, cycles,
  modules, labels, states and users were the same afterwards.
- **Menus and dates.** On a board, 75 presses on the text, the empty part and the icon of menus,
  pickers and calendars all did what they should and left the panel open. The main menus and the
  dates also worked in lists, tables, project views, calendars, Gantt charts, on the pages of
  cycles and modules, and by simulated touch. The dates were read back from the database.
- **Closing the panel.** 36 presses outside it, on the board, another card, the sidebar and the
  header, with and without a menu open, were compared with `0.9.20`. Everything that closed or
  switched the panel there still does.
- **Escape.** In 42 cases with a new work item, an edit, a copy, a draft and a Workshop, with
  the focus in six places, the dialog and the typed title stayed.
- **Messages on phones.** At 390 by 844, 360 by 640 and 844 by 390 pixels, **Save**
  and **Discard** stayed free after a failed save, and so did the buttons of a page
  header, of God Mode and of a published board.
- **What `0.9.20` brought** was tested again: saving after a lost answer, the edit dialog whose
  work item leaves the list, copies, and archived cycles and modules. All cases passed.
- **Grouped lists and speed.** 48 grouped lists matched the database. The response times differ
  from those of `0.9.20` only by the usual spread.
- **Regression scripts.** 164 checks passed and 5 failed, the same five as on `0.9.20`. Three
  concern live collaboration and two published pages; the
  [`0.9.18` notes](hangar-v0.9.18.md#known-limitations-and-rollback) name them.

**The newer `ws`** was tested on its own, with a live server built with it, Redis, a stand-in
for the API and two editor clients. Each client got the other's edits. After a cut connection
and after a restart of the server, both connected again and the missed edits arrived. A message
above the limit of 10 MiB was refused, and the other clients went on working.

**On Kubernetes**, images and the chart built from the code of `0.9.23-rc.1` passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the network
rules, upgrades to the same chart with a changed value and uninstalls it.

The figures in these notes come from tests on shared machines. They are measurements, not a
promise: yours depend on your data and hardware.

**Not tested yet:** the four vulnerabilities of `ws` themselves, because only the installed
versions were checked; live collaboration for longer than five minutes at a time; an upgrade
from a release older than `0.9.20` to this code, which was tested only with `0.9.21-rc.1`;
Docker, Swarm and a running all-in-one image; on Kubernetes, the upgrade from `0.9.20` and the
rollback to it; tabs left open across the upgrade, except pages in the editor; Firefox, Safari,
real phones and a screen reader; browsers without CSS anchor positioning; archiving from the
panel, and the due date of a sub-work item in the calendar and Gantt layouts; an upgrade from an
older release with much data, open invitations or waiting tasks, and any upgrade while tasks
other than codes wait; migration `db.0137` on a very large table or beside a `pg_dump` that
lasts minutes while people work; a rollback to a release older than `0.9.19`; a complete restore
of an installation with its files, RabbitMQ and Valkey; a real Google Calendar; published boards
with archived cycles or modules; load from many people at once outside the page editor; and,
from the limits below, RabbitMQ down during a create, and a changed trainer or project between
two attempts.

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
- In the panel of a work item, Escape stops working after some menus of its sub-work items: the
  "+", display and filter menus, and the state and due date of a sub-work item. It works again
  when something else has the focus. The arrow button and a press beside the panel close it.
- After Escape has closed a menu such as state or assignees, or a calendar, in the panel, it has
  to be pressed twice more to close the panel.
- On a phone held sideways, the work item dialog leaves only a few pixels for its form, so the
  description and the properties are hard to reach. Hold the phone upright.
- On a published board on a desktop, the message of a comment that failed covers **Comment**
  until it goes away or is closed with its X.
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
- The description of a work item is not edited live together, as on `0.9.20`: a change by
  somebody else appears after a reload. Live collaboration works on pages.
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
- The `live` and `space` images have the older `ws` again, without the security fixes.

To go back:

- **Compose:** run `HANGAR_RELEASE=v0.9.20 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.20 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.20`.
- **All-in-one image:** name the `v0.9.20` image, because the `stable` tag now points to
  `0.9.23`.

The release check in this release's script never refuses an older release. What the [`0.9.20`
notes](hangar-v0.9.20.md#known-limitations-and-rollback) say about rolling back further still
holds, because this release has the same database:

- **To `0.9.19`:** it runs on the database that migration `db.0137` has changed. Leave the
  migration applied and do not restore a backup. What `0.9.20` brought is then missing again.
- **To a release older than `0.9.19`:** not tested on that database. If you need it, try it on a
  copy of your database first, or restore the backup you made before `db.0137` ran.

The release candidates `0.9.20-rc.1`, `0.9.21-rc.1` and `0.9.23-rc.1` are superseded and are not
rollback targets. Neither are `0.9.21` and `0.9.22`: they were never published, and the image
tags that exist for some of their images do not make a complete release.
