## Security and privacy

`0.9.18` copies a work item together with its sub-work items, lets people choose a
Workshop's checklist when they create the Workshop, tells them about the tasks a checklist
gives them, corrects the due dates of these tasks, and keeps sign-in codes when the API
restarts. These notes cover everything it brings compared with `0.9.17`. It has the code of
its second release candidate, `0.9.18-rc.2`.

Permissions and the ways to sign in do not change. Three things concern what other people
and systems get to see:

- **Checklist notifications name tasks only to people who have to do with them.** New tasks
  are named to the people who hold them, a changed due date also to those who follow the
  task. Former members of the project get nothing, and neither do guests who cannot see the
  Workshop.
- **Webhooks now also get the tasks of a checklist.** Each task that a checklist creates
  sends the same work item event as one made by hand, and so does each copied sub-work item.
- **Copied images are files of their own.** When a work item is copied with its sub-work
  items, deleting the original does not remove the images of the copies. Copies with more
  than 50 images are an exception, see the limits below.

## Migrations and compatibility

**Copy a work item together with its sub-work items.** When a work item has sub-work
items, "Make a copy" offers "Copy sub-work items too", on by default
([#814](https://github.com/szymczag/hangar/issues/814)). So a work item can serve as a
model for onboarding, a release or other work that comes back. The copy and its sub-work
items are saved together, or nothing is saved.

- Copied are the title, the description with its images, priority, labels, estimate, type,
  custom property values and the assignees who can still hold work in the project. A message
  says how many assignments were left out.
- State and dates start fresh. Cycle, modules, links, attachments, comments, relations and
  deeper levels are not copied.
- Every assignee is notified about every copied sub-work item, as for one made by hand.
  People mentioned in a copied description are not notified again.
- On a Workshop, the copied items take the place of a checklist. Those that came from one get
  their due dates when the new Workshop is scheduled.

The menu entries **Make a copy** and **Delete** now also work in the menu of a work item
opened beside a list. Until now, a click with the mouse closed that view and nothing
happened. [Copying a work item with its sub-work items](../copying-work-items.md)
describes the details.

**Sign-in codes keep working when the API restarts.** The same holds for codes for a
changed address ([#723](https://github.com/szymczag/hangar/issues/723)). Until now, every
start of the API emptied the whole cache. It now removes only cached responses. Codes that
were requested on `0.9.17` before this upgrade keep working too, until they expire after
ten minutes, as long as Valkey keeps its data.

**Choose a Workshop's checklist when you create the Workshop.** The dialog has a
"Checklist" field: the default template is preselected, and other templates or "No
checklist" can be chosen ([#821](https://github.com/szymczag/hangar/issues/821)). "Show
tasks" lists the tasks with their days and people, and in the planner, where the session is
known, also with their dates. The same field is in the planner's "Create workshop", in
"Import from calendar", when the type of a work item changes to Workshop and when a draft
moves to a project.

- Exactly the chosen checklist is added. Until now the planner added its choice to the
  default one, and in a workspace with a default template there was no way to do without it.
- After a Workshop is created, imported or made from a draft, Hangar says how many tasks were
  added, how many of them are due today because their day had passed, and who was left out.
  After a change of the type it says only that the work item was updated.
- If the list of templates cannot be loaded, the dialog says that the default checklist, if
  there is one, is added, and offers **Retry**.
- For a new Workshop, it is now enough to name the trainer in **Trainers**; they become the
  assignees. Before, **Assignees** had to be filled in too. When an existing work item becomes
  a Workshop, **Assignees** is still needed.
- When the server refuses an edit, the dialog of any work item now keeps the title and the
  chosen checklist. Before, the form was cleared.
- The public API and accepted intake items have no such field and get the default checklist,
  as before.

**People are notified about their Workshop checklist tasks.** Until now nobody was told
about new ones ([#820](https://github.com/szymczag/hangar/issues/820)). Everyone who gets
tasks from a checklist now gets one notification with their number, and one when a new
schedule changes their due dates. The email lists the tasks. The person who made the change
gets none.

- The tasks appear in **Your work** and in the workspace views **Assigned**, **Created** and
  **Subscribed**, which now show sub-work items by default.
- They stand in the order of the checklist. Workshops created on `0.9.17` or earlier keep
  their tasks in the reverse order. Sub-work items can also be ordered by due date.

**Workshop checklist tasks get the right due dates.** Tasks "after" a Workshop count from
its last day instead of its first, so in a training of three days they no longer fall
due while it is still running ([#822](https://github.com/szymczag/hangar/issues/822)).

- A task whose day has passed when the Workshop is planned is due today, unless the Workshop
  itself is over.
- When the Workshop moves, finished and cancelled tasks keep their dates, as do dates set by
  hand.
- Removing the schedule clears the dates it had given to unfinished tasks. Before, they
  stayed.
- The page shows the new dates at once, and a message says how many changed.
- In **Settings → Workshop checklists**, you now type a number of days and choose "days
  before", "on the day" or "days after"
  ([#819](https://github.com/szymczag/hangar/issues/819)). A new row starts as 7 days
  before.
- The answer of the public API to saving a schedule has the new field `checklist_dates`.

If only a part of a work item can be saved, the dialog now says which. A work item is saved
first, then its cycle, its modules and, after an edit, its custom properties. When one of
these later steps fails, the dialog stays open with "The work item was saved, but this part
was not" and the name of the part.

- The next **Save** or **Update** repeats only what failed and what comes after it, and sends
  what was changed in the meantime. Until now, a second **Save** created a second work item,
  with a second checklist and second copies of the sub-work items.
- A new work item exists from the first **Save** on. Until the rest is saved, its project
  cannot be changed. If you close the dialog instead, the work item stays without the missing
  part, and no draft is offered.
- After an edit, a cycle or module that could not be saved is no longer shown as saved.
- Adding a work item to the cycle it is already in succeeds and changes nothing. Until now it
  was refused, so a retry could not succeed after a lost answer. The public API does not
  change here.

Most pages for signed-in people download about 16 KiB (1.5%) more JavaScript, compressed, on
the first load than on `0.9.17`. The sign-in page and published boards did not grow.

Read these notes before you upgrade from `0.9.17`:

1. **Check your Workshop checklists after the upgrade.** In earlier versions, a minus typed
   in the field for the days was lost, so a task meant for 7 days before the Workshop can be
   stored as 7 days after it. A workspace administrator opens each template in **Settings →
   Workshop checklists** and corrects it. This changes only Workshops created later: correct
   the due dates of tasks that already exist by hand. Installations without trainer capacity
   (`ENABLE_GOOGLE_CALENDAR_CAPACITY`) have no checklists.

2. **Workshops of several days keep their "after" dates for now.** The upgrade changes no due
   date. The tasks of a Workshop that is already scheduled count from its last day only once
   its first or last day changes.

3. **Some people have to switch on "Show sub-work items" once.** Whoever ever changed a
   display setting in **Your work** or in the views **Assigned**, **Created** or
   **Subscribed**, for example the grouping, has "sub-work items hidden" saved with it in that
   browser. They do not see checklist tasks there until they switch on **Show sub-work items**
   under **Display**.

4. **Request limits go on across a restart of the API.** Wait until the time of the limit is
   over. To clear the sign-in limits of one account, run
   [`clear_signin_budget`](../sign-in-rate-limits.md). `manage.py clear_cache` without an
   option still empties everything, codes included. A changed OIDC discovery document can take
   up to 15 minutes to be used, also after a restart; the
   [guide](../federated-sso-security.md) has a command for using it at once.

5. **On Kubernetes, do not change settings in God Mode during the upgrade.** The old and the
   new API run side by side for a short time. The two keep
   cached responses under different names, so the new API can show the old value of a setting
   that was saved through the old one for up to two hours. If that happens, save the setting
   again. On Compose and Swarm the old version is stopped first.

6. **One background task is new**, `plane.ext.tasks.notify_checklist_people`. It sends the
   checklist notifications, and its message has only ids and the kind of change. A worker of
   `0.9.17` discards it and logs its name and id. So if a checklist is added or a Workshop
   moved while old workers still run beside the new API, as they can on Kubernetes, nobody
   is told about it; the tasks and their dates are right. The workers need not be stopped for
   this upgrade. To lose no notification, do it when nobody plans Workshops, or [stop the
   workers first](../kubernetes/operations.md#workers-before-the-api).

7. **Expect more webhook requests.** Until now, tasks created by a checklist sent none. A
   checklist can have 30 tasks and a copy 100 sub-work items, and each sends a request to
   every webhook for work items.

No migration. This release adds no database, `ext` or license migration compared with
`0.9.17`.

One setting is new: `ISSUE_COPY_RATE_LIMIT` (default `30/hour`), how often one person can copy
a work item together with its sub-work items. The Compose file passes it on, `setup.sh
upgrade` adds it to `plane.env`, and a malformed value stops the API at the start, as for the
other limits. On Kubernetes the default applies: it cannot be changed through the chart
in this release. The chart's values, templates and Secrets are those of `0.9.17`.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so every
image digest changes. Of the application code, `api` and `web` change; the workers use the
`api` image, and `space`, `admin` and `live` only get rebuilt shared packages. The
all-in-one image bundles all of them.

Upgrade from `0.9.17` or a candidate of `0.9.18`. The installers pick `0.9.18` on their own
as the latest stable release, but an older script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.18`, verifies it and changes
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
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.18`, the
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

Use the `v0.9.18` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.18`. The values need no change.

From `0.9.18-rc.2`, only the release notes, the in-app release notes and the guides change.
On `0.9.18-rc.1`, saving again after only a part of a new work item could be saved still
creates a second one, and adding a work item to the cycle it is already in is refused. From
either candidate, notes 1 to 7 need not be followed again.

On Compose, background tasks that wait are kept, as described in the
[`0.9.17` notes](hangar-v0.9.17.md). Upgrading from a release older than `0.9.17`, including
its candidates, also brings what those notes and the notes of the releases before it
describe; read them first.

Product version is `v0.9.18`, Git tag `hangar-v0.9.18`, Helm chart
version `0.9.18`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.18`.

## Known limitations and rollback

**Tested on the release candidates.** The published `0.9.18-rc.1` and `0.9.18-rc.2`, which
has this release's code, were tested on one complete Compose installation with 16 cores, one
API process and synthetic data. It ran with Podman and podman-compose, not with Docker. The
installation went from `0.9.17` to each candidate and back to `0.9.17`, and also from the
first candidate to the second. The results below are from `0.9.18-rc.1` unless they say
otherwise.

- **Upgrade and rollback.** With `setup.sh`, all of them worked without a migration, and the
  containers ran the published images. From the stop of the services until Hangar was ready
  it took 55 to 65 seconds. In `plane.env`, only `APP_RELEASE` changed, and
  `ISSUE_COPY_RATE_LIMIT` was added by the upgrade and removed by the rollback.
- **Backup.** A backup of `0.9.17` was restored into throwaway databases, once from the
  `pg_dump` and once from the copied data directory. Both were identical to the database at
  the time of the backup. The archives of the files, RabbitMQ and Valkey were checked for
  damage, not restored.
- **Codes.** Sign-in codes and codes for a changed address that were requested on `0.9.17`
  worked after the upgrade to each candidate, also after one more restart of the API. So did
  codes requested on `0.9.18-rc.1` after the upgrade to `0.9.18-rc.2`. Codes requested on the
  first candidate were refused after the rollback.
- **What a rollback changes** was as described below, for waiting emails, queued
  notifications, due dates and the default checklist.
- **Copies.** On a quiet machine, a copy with 30 sub-work items, half of them with an image,
  took about 0.6 to 1 second, and one with 100 took 1.7 to 1.8 seconds. It takes longer while
  the workers are busy: 7.5 seconds once for 100. The limits of 100 sub-work items, 50 images
  and 30 copies an hour worked as described.
- **Checklists** from the dialog, the planner, a draft and the public API, with Workshops of
  one and of three days, at short notice, around midnight, moved and with the schedule
  removed. The planner used a simulated calendar. Everybody who got tasks was told once, and
  the email listed the tasks.
- **Saving again**, on `0.9.18-rc.2`. In 42 cases in a browser, the cycle, the modules, the
  custom properties or the images could not be saved, or the answer was lost. They covered new
  work items, edits, copies and Workshops, from the list and from the pages of a cycle and of
  a module. In every case there was one work item in the end, and nothing was added to it
  twice. Only the history can name an added module twice when the answer was lost. The browser
  was Chromium, and Firefox for four cases. The dialog, the choice of the checklist and saving
  again also worked at phone width.
- **Adding to a cycle**, on `0.9.18-rc.2`, with one and with four API processes: adding the
  same work items again, also twice at the same moment, left each in the cycle once, with one
  entry in the history.
- **Speed.** `0.9.17` and both candidates were measured in turns on the same data. Boards,
  also filtered by two labels, took the same time on all three.
- **Regression scripts.** On both candidates 163 checks passed and 5 failed, the same five as
  on `0.9.17-rc.2`. Three concern live collaboration: the merged text after a guest reloads
  the page, and two checks of how a forced close of the connection is answered. Two concern
  published boards: a signed-in upvote and an emoji reaction. Separate checks passed: a pass
  through the interface in a browser, a public board, 16 uploads at once, and an export with
  its signed download link.

**On Kubernetes**, images and the chart built from the code of each candidate passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the network
rules, upgrades to the same chart with a changed value and uninstalls it.

The figures in these notes come from these tests, on shared machines. They are
measurements, not a promise: yours depend on your data and hardware.

**Not tested yet:** Docker, Swarm and a running all-in-one image; on Kubernetes, the
upgrade from `0.9.17` and the rollback to it; an upgrade while tasks other than codes wait;
a complete restore of an installation with its files, RabbitMQ and Valkey; a real Google
Calendar, and **Import from calendar** on a complete installation; notifications while
workers of both versions run; Firefox beyond the four cases above; and Safari and a screen
reader.

Limits of the new functions:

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

Known problems of the new functions:

- When only a part of a new Workshop or of a copy with sub-work items could be saved, and
  people were left out as well, the warning about these people can cover the message that
  names the missing part, on a phone completely. If the dialog stays open after **Save**,
  press **Save** again: nothing is lost, and this saves the rest
  ([#844](https://github.com/szymczag/hangar/issues/844)).
- A checklist notification stays under **Assigned to me** in the inbox after the person is no
  longer assigned to the tasks ([#827](https://github.com/szymczag/hangar/issues/827)).
- In the order menu of sub-work items, **Start date** ascending has no effect
  ([#826](https://github.com/szymczag/hangar/issues/826)).

Known problems, not new in this release:

- When only a part of an edit can be saved, the dialog can disappear, together with the values
  that were not saved. This happens when the edit moves the work item out of its list or
  group, for example the module changed on the page of that module, also when just that change
  failed. Open the work item again and check it
  ([#836](https://github.com/szymczag/hangar/issues/836)).
- When the connection breaks after a new work item was created and before the answer arrives,
  the dialog says that it could not be created, and saving again creates a second one. Look at
  the list before you save again ([#838](https://github.com/szymczag/hangar/issues/838)).
- In lists and boards grouped by module, label or assignee, a work item is missing after its
  last module, label or assignee was removed, and the counts are too low. The page shows this
  only after a reload. Without grouping, the work item is listed
  ([#842](https://github.com/szymczag/hangar/issues/842)).
- A work item that is added to two cycles at the same moment can end up in both. Transferring
  the work items of one of these cycles to the other is then refused. Remove the work item
  from one of the two ([#839](https://github.com/szymczag/hangar/issues/839)).
- **Make a copy** leaves the custom properties of the copied work item itself empty
  ([#816](https://github.com/szymczag/hangar/issues/816)). Those of its sub-work items are
  copied.
- A copy made without sub-work items keeps showing the image files of the original. They
  stop loading when the original is deleted
  ([#815](https://github.com/szymczag/hangar/issues/815)).
- After **Make a copy** with **Create more** switched on, the next work item is saved with
  the description of the copied one, although the editor looks empty. Type something into
  it or check the work item ([#818](https://github.com/szymczag/hangar/issues/818)).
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
- The total of project and module boards grouped by label, assignee or module can
  be wrong, and archived and cycle lists fail when grouped by creator or start
  date ([#758](https://github.com/szymczag/hangar/issues/758)).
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
  log quickly, as on `0.9.17`.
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
  as on `0.9.17`; the edit is stored.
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

**Rolling back to `0.9.17`** needs no schema change, no worker stop and no change to the
values or `plane.env`. Copied work items and checklist tasks stay as they are. What changes:

- **Codes stop working.** The API of `0.9.17` empties the cache at every start, so sign-in
  codes and codes for a changed address requested before have to be requested again.
- **Due dates count the old way again.** The next time somebody saves the schedule of a
  Workshop, `0.9.17` recalculates all dates that its checklist had set: tasks "after" count
  from the first day, finished tasks move too, and a task that was due today because its day
  had passed gets that past day. Dates set by hand stay. If the dates matter, do not save
  schedules on `0.9.17`, or check the tasks afterwards.
- **Checklist emails that still wait** are sent by `0.9.17` without the list of tasks: they
  name only the Workshop and the person who changed it. Hangar sends such emails every five
  minutes, so few can wait. Checklist notifications already in the inbox stay, with a clumsy
  text.
- **Checklist notifications still in the queue** are discarded by the workers of `0.9.17`,
  which log the name and id of the task. The message holds no personal data except ids, so the
  queue need not be drained.
- **On Kubernetes, do not change settings in God Mode during the rollback either.** The API of
  `0.9.17` can otherwise show the old value of a setting for up to two hours. If that happens,
  save the setting again.
- The default checklist is added to every new Workshop again, also beside another one chosen
  in the planner.
- After a cycle or module could not be saved, saving a new work item again creates a second
  one again.

To go back:

- **Compose:** run `HANGAR_RELEASE=v0.9.17 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.17 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.17`.
- **All-in-one image:** name the `v0.9.17` image, because the `stable` tag now points to
  `0.9.18`.

`setup.sh upgrade` to `0.9.17` removes `ISSUE_COPY_RATE_LIMIT` from `plane.env`; `0.9.17` does
not use it. A rollback itself changes no data in the database. The release check in this
release's script never refuses an older release. Rolling back further works as the
[`0.9.17` notes](hangar-v0.9.17.md#known-limitations-and-rollback) describe. Rolling back to
`0.9.18-rc.2` or `0.9.18-rc.1` is not supported, because they are superseded.
