## Security and privacy

`0.9.19` keeps work items in grouped lists after their last label, assignee or module was
removed, makes boards load faster, and keeps the message about a part that was not saved in
front. These notes cover everything it brings compared with `0.9.18`. It has the code of
its release candidate, `0.9.19-rc.1`.

Permissions and the ways to sign in do not change. One thing concerns what other people get
to see:

- **Published boards name only current modules.** A work item on a published board no longer
  names modules it was removed from.

## Migrations and compatibility

**Work items stay in grouped lists without a label, assignee or module.** When the last
label, assignee or module of a work item is removed, lists and boards grouped by it now show
the work item under "None"
([#842](https://github.com/szymczag/hangar/issues/842)). Until now it was missing there after
the next reload.

- This holds for the lists of projects, cycles, modules, views, epics, profiles and the
  archive, also with sub-groups. The page of a published board groups only by state; scripts
  that group its data by label or module get the same result.
- Work items that were missing come back on their own. Nothing has to be repaired.
- Loading more in a "None" group now finds the same work items as the group itself.

**Unassigned work items appear on boards grouped by assignee with sub-groups.** Until now,
the group "None" was left out as soon as such a board had sub-groups.

**The total of a grouped list counts every work item once.** A work item with two labels
appears in two groups of a board grouped by label. The number beside the title now counts it
once; before, it could be counted more than once
([#758](https://github.com/szymczag/hangar/issues/758)). The number of a group is still the
number of work items in it. Only the row of a sub-group adds up its columns, as before:
there, a work item that is in two columns counts twice.

**Project and published boards load faster.** Most of the gain comes from a cheaper way to
count the total. The median answer of the API was measured with 10,001 work items on a
complete Compose installation with one API process:

| Request                                        | `0.9.18` | `0.9.19` |
| ---------------------------------------------- | -------- | -------- |
| Project board by state                         | 518 ms   | 188 ms   |
| Project board by label                         | 1439 ms  | 368 ms   |
| Project board by module                        | 506 ms   | 260 ms   |
| Project board by assignee                      | 1252 ms  | 335 ms   |
| Project board by state, sub-groups by label    | 2020 ms  | 866 ms   |
| Project board by label, sub-groups by assignee | 4331 ms  | 1765 ms  |
| Published board by state                       | 1074 ms  | 799 ms   |
| Load more in "None"                            | 125 ms   | 93 ms    |

- Lists without grouping, and a cycle with 2,000 work items grouped by label, take as long as
  before.
- A profile grouped by label can take a little longer when it has very many work items: with
  20,000 it took about 5 to 7 % longer on a development setup. With about 1,400 on the
  complete installation, the time was the same.

**The message about a part that was not saved stays in front.** When a new work item was
created but its cycle, modules or custom properties could not be saved, a warning about
people who were left out could cover the message that names the missing part, on a phone
completely ([#844](https://github.com/szymczag/hangar/issues/844)).

- These warnings now wait until the work item is complete, or until the dialog is closed
  without the rest. Each appears once, however often you save again, and also when you close
  the dialog while it is saving.
- The next **Save** takes the old error message away, also when you edit a work item.
- Saving a work item again with a module it is already in records no second entry in its
  history. That could happen when the answer to the first attempt was lost.
- Closing the dialog while it saves again no longer lists a new sub-work item twice in its
  parent until a reload ([#850](https://github.com/szymczag/hangar/issues/850)). The list now
  gets the work item once, when the save ends.
- In the Workshop Planner, a work item chosen after closing the dialog stays chosen when that
  save ends. Until then, **Create workshop** is offered again.

Read this before you upgrade:

1. **Expect more work items in grouped lists, and other totals.** Work items that lost their
   last label, assignee or module appear under "None", so the number of that group can rise.
   The total of a board grouped by label, assignee or module can change: each work item counts
   once, and those that were missing count too.
2. **Scripts that use the web app's own API** (`/api/`) see the same in grouped lists:
   `total_count` is the number of different work items. The filters `labels=None`,
   `assignees=None`, `module=None` and `cycle=None` now also find work items whose last one
   was removed, in lists, analytics and profile statistics. On drafts they never worked; the
   answer is now a 400 error that says so. A filter without a value, such as `labels=null`, no
   longer leaves out work items whose last one was removed. `issues/list/` ignores grouping
   parameters, which could end in an error. The public API (`/api/v1/`) does not change.

No migration, no new setting and no new background task. This release adds no database,
`ext` or license migration compared with `0.9.18`, and the chart's values, templates and
Secrets are those of `0.9.18`.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so every
image digest changes. Of the application code, `api` and `web` change; the workers use the
`api` image, and `space`, `admin` and `live` are only rebuilt. The all-in-one image bundles
all of them.

Upgrade from `0.9.18` or `0.9.19-rc.1`. The installers pick `0.9.19` on their own
as the latest stable release, but an older script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.19`, verifies it and changes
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
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.19`, the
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

Use the `v0.9.19` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.19`. The values need no change.

From `0.9.19-rc.1`, only the release notes, the in-app release notes and the guides change.
Notes 1 and 2 need not be followed again.

On Compose, background tasks that wait are kept, as described in the
[`0.9.17` notes](hangar-v0.9.17.md). Upgrading from a release older than `0.9.18`, including
its candidates, also brings what those notes and the notes of the releases before it
describe; read them first, beginning with the [`0.9.18` notes](hangar-v0.9.18.md).

Product version is `v0.9.19`, Git tag `hangar-v0.9.19`, Helm chart
version `0.9.19`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.19`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.19-rc.1`, which has this release's
code, was tested on one complete Compose installation with 16 cores, one API process and
synthetic data. It ran with Podman and podman-compose, not with Docker, and the browser was
Chromium.

- **Upgrade and rollback.** With `setup.sh`, the installation went from `0.9.18` to the
  candidate, back to `0.9.18` and to the candidate again. No migration ran, the containers ran
  the published images, and in `plane.env` only `APP_RELEASE` changed. From the start of the
  command until Hangar was ready, it took 57 to 68 seconds.
- **Codes.** Sign-in codes and codes for a changed address that were requested before each of
  these steps still worked after it, and also after one more restart of the API.
- **Grouped lists.** In 48 lists, every group, count, total and further page was compared with
  the database, for an administrator and for a guest who sees only their own work items. All
  48 matched; on `0.9.18`, 38 of them did not. They covered projects, cycles, module pages, the
  archive, profiles and published boards, by label, assignee, module and state, and in
  seven combinations with sub-groups.
- **Work items that `0.9.18` left out** came back after the upgrade without any repair. In the
  browser, removing the last label, assignee or module, dragging out of "None" and back, and
  loading more there showed the right work items at once and after a reload.
- **Messages.** A Workshop with a checklist and a copy with 30 sub-work items, whose cycle could
  not be saved, on a desktop and at phone width: saved again until it worked, discarded after
  the error, and discarded while a save was running (at phone width mostly with the Workshop).
  The error stayed in front as long as something was left to save, each warning came once, and
  there was one work item in the end.
- **New sub-work items and the Workshop Planner.** After closing the dialog during a save, a
  new sub-work item was listed once in its parent, and the planner kept the work item chosen
  meanwhile, at both widths.
- **Regression scripts.** 163 checks passed and 5 failed, the same five as on `0.9.18-rc.2`.
  Three concern live collaboration and two published boards; the
  [`0.9.18` notes](hangar-v0.9.18.md#known-limitations-and-rollback) name them. Separate checks
  of pages in the browser, a public board, 16 uploads at once and an export passed.

**On Kubernetes**, images and the chart built from the code of the candidate passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the network
rules, upgrades to the same chart with a changed value and uninstalls it.

The figures in these notes come from tests on shared machines. They are measurements, not a
promise: yours depend on your data and hardware.

**Not tested yet:** Docker, Swarm and a running all-in-one image; on Kubernetes, the upgrade
from `0.9.18` and the rollback to it; an upgrade while tasks other than codes wait; a complete
restore of an installation with its files, RabbitMQ and Valkey; a real Google Calendar;
Firefox, Safari and a screen reader; on a complete installation, a partly saved edit at phone
width and a profile with 20,000 work items; and load from many people at once.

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
  that of a Workshop, until it goes away or is closed with its X.
- Choosing **Save to Drafts** while a new work item is still being saved leaves a draft beside
  it. Nothing is lost; delete the draft.
- When only a part of an edit can be saved, the dialog can disappear, together with the values
  that were not saved. This happens when the edit moves the work item out of its list or
  group, for example the module changed on the page of that module, also when just that change
  failed. Open the work item again and check it
  ([#836](https://github.com/szymczag/hangar/issues/836)).
- When the connection breaks after a new work item was created and before the answer arrives,
  the dialog says that it could not be created, and saving again creates a second one. Look at
  the list before you save again ([#838](https://github.com/szymczag/hangar/issues/838)).
- Lists and boards grouped by module do not show a work item whose modules are all archived,
  also not under "None", and those grouped by cycle do not show the work items of an archived
  cycle. The total counts them. Without this grouping they are listed
  ([#848](https://github.com/szymczag/hangar/issues/848)).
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
  log quickly, as on `0.9.18`.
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
  as on `0.9.18`; the edit is stored.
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

**Rolling back to `0.9.18`** needs no schema change, no worker stop and no change to the
values or `plane.env`, and it changes no data. Sign-in codes keep working, and the queue need
not be drained. What changes back:

- Work items whose last label, assignee or module was removed are missing again in lists
  grouped by it. They are not lost: without grouping they are listed. Unassigned work items
  are missing again on boards grouped by assignee with sub-groups.
- Totals of grouped lists can count a work item more than once again, and boards take as long
  as before.
- A published board can name modules again that a work item was removed from.
- A warning can again cover the message about a part that was not saved, and closing the dialog
  while it saves again can list a new sub-work item twice until a reload.

To go back:

- **Compose:** run `HANGAR_RELEASE=v0.9.18 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.18 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.18`.
- **All-in-one image:** name the `v0.9.18` image, because the `stable` tag now points to
  `0.9.19`.

The release check in this release's script never refuses an older release. Rolling back
further works as the [`0.9.18` notes](hangar-v0.9.18.md#known-limitations-and-rollback)
describe. Rolling back to `0.9.19-rc.1` is not supported, because it is superseded.
