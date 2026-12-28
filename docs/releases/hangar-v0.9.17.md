## Security and privacy

`0.9.17` tries email again when the mail server is unreachable, lets the workers say why
a task failed or why they stopped, opens a project with fewer requests, and loads the
editor and the charts only when they are needed. These notes cover everything it brings
compared with `0.9.16`. It has the code of its second release candidate, `0.9.17-rc.2`.

Permissions and the way people sign in do not change. Three things concern privacy and
access:

- **The new lines in the worker log leave out personal data and secrets.** They name the
  task, its id and the type of the error with its stack frames, but not the task's
  arguments, the body of a message or the text of an error. The line for a refused login
  to RabbitMQ has RabbitMQ's answer, which can name the user or the virtual host, but
  never the password.
- **Codes and links that no longer work are not sent.** Before every attempt, also the
  first, Hangar checks that a code is still the current one, or that an invitation is
  still open. There is one exception: a code for a changed address that expired before its
  first attempt is still sent, but does not work. A forbidden mail server address is
  still refused at once.
- **The notice about a changed email address is now true for both addresses.** It goes to
  the old and the new one, and told both that they can be used to log in. The old address
  now reads that it can no longer be used to log in to this account. If Hangar no longer
  knows which account it was, for example because the address was changed just before the
  upgrade, the notice only says that the address was changed.

## Migrations and compatibility

**Email is tried again when the mail server is unreachable.** Until now, a sign-in code, a
password reset, an invitation or another account email was lost if the mail server could
not be reached at that moment ([#784](https://github.com/szymczag/hangar/issues/784),
[#787](https://github.com/szymczag/hangar/issues/787)).
Hangar now tries it again when the server certainly did not accept it: it was
unreachable, its name could not be resolved, or it refused for the moment (a 4xx answer,
for example greylisting). How long depends on the email:

| Email                                                                                          | Attempts | Over about               |
| ---------------------------------------------------------------------------------------------- | -------- | ------------------------ |
| Sign-in code, code for a changed address, password reset, activation notice                    | 6        | 8 minutes                |
| Invitation, "added to a project", notice about a changed address or a deactivated account      | 19       | 2 h 40 min to 3 h 20 min |
| Work item notification that is not encrypted, with `EMAIL_DELIVERY_V2_ENABLED=1` as without it | 5        | 20 minutes               |

- Two emails are not tried again: the unencrypted email with an analytics export, and the
  unencrypted notice that a webhook was turned off
  ([#801](https://github.com/szymczag/hangar/issues/801)).
- A final refusal (5xx), such as a wrong password, is not tried again. There is one
  exception: with `EMAIL_DELIVERY_V2_ENABLED=0`, a work item notification is tried again at
  the next five-minute runs, up to five attempts in all.
- If the connection breaks after the email was handed over, it may have arrived. Account
  email is then not sent again, so nobody gets a code twice.
- Before every attempt, Hangar checks that an email of the second row is still true. An
  invitation that was withdrawn, answered, has expired or was sent again is not sent. Nor
  is "added to a project" when the person was removed, or the deactivation notice when
  the account is active again.
- After six attempts, invitations and notices wait 10 minutes and then up to 15 minutes
  each time. These waits differ at random, so that many emails do not come due together.
- Account email that is given up leaves one line in the worker log. The line is JSON only.
  Its field `message` starts with `Account email not sent` and names the task and the kind
  of error. With `EMAIL_DELIVERY_V2_ENABLED=1` there are also JSON lines whose `message`
  starts with `Clear email` or `Encrypted email`; they name the outbox row.

**Workers log why a task failed or why they stopped.** `worker`, `external-worker`,
`mail-worker`, `import-worker` and `beat-worker` now log errors that a task does not catch
itself, exceeded time limits, lost worker processes, messages they cannot run, lost
connections to RabbitMQ and the reason why they stop at the start
([#776](https://github.com/szymczag/hangar/issues/776)).

**Opening a project sends fewer requests.** The project's labels, states, members, cycles,
modules and views are requested once, when the user's role in the project is known, and the
modules of other projects are no longer loaded with them
([#711](https://github.com/szymczag/hangar/issues/711)). In a test with 30 work items, a
link to a project took 32 API requests instead of 43 when the role arrived late, and 32
instead of 33 when it arrived in time. If the request for the modules, cycles or views
fails, it is tried again up to three times instead of leaving a placeholder until a
reload. A module that was archived and restored in another session appears when the
browser fetches the list again, for example after a lost connection. While you only move
between the pages of one project, it does not appear.

**Work items, settings and published boards download less before they open.** The editor,
the charts and the Markdown parser are now loaded when something on the page needs them
([#710](https://github.com/szymczag/hangar/issues/710)). JavaScript for the first load of
a page, compressed with gzip:

| Page                | Before   | Now      |
| ------------------- | -------- | -------- |
| Published board     | 1107 KiB | 545 KiB  |
| Project work items  | 1780 KiB | 1104 KiB |
| Cycle               | 1793 KiB | 1119 KiB |
| Members in settings | 1517 KiB | 988 KiB  |

- In a test with 10 Mbit/s, 40 ms per request and an empty browser cache, the work items
  showed after 5.0 instead of 5.3 seconds, a cycle after 4.6 instead of 5.4, the members
  after 4.5 instead of 4.8, and a published board after 1.3 instead of 1.9. The home page
  and the sign-in page download less too, but showed at the same time as before in an
  earlier test.
- **The price: the first editor takes longer if you open it right after the page.** In the
  same test, the description in the create dialog was there after about 0.9 seconds instead
  of 0.1, and the content of the first work item opened beside the list after 0.9 instead
  of 0.4. Until then you see a placeholder. The title can be typed and the work item saved
  at once.
- Hangar loads the editor by itself five seconds after the page. From then on the dialog
  opens as fast as before. The first work item opened beside the list still needs a small
  download, in this test 0.8 instead of 0.4 seconds; the next ones open as before
  ([#809](https://github.com/szymczag/hangar/issues/809)).
- On a published board, the editor is not loaded ahead. The first work item that a visitor
  opens shows its content after about 0.9 seconds instead of 0.2, the next ones as fast as
  before.
- In an earlier test with a processor four times slower, these first openings took 1.2 to
  2.0 seconds.
- Pages that show an editor at once, such as the full page of a work item and the
  notifications, download about as much as before.

If such a part cannot be loaded, its place shows a message with a Refresh button, and the
page does not reload by itself. So text that is typed elsewhere on the page stays.

A missing picture of an empty list, for example "No activity yet", no longer reloads the
page either ([#797](https://github.com/szymczag/hangar/issues/797)). In a tab older than
an upgrade, that could lose a comment that was typed but not sent. **This does not protect
the upgrade to this release:** a tab that is already open still runs the code of the older
version. Ask people to send their comments before the upgrade and to reload their tabs
after it.

Read these notes before you upgrade from `0.9.16`:

1. **On Compose, this is the first upgrade that keeps the waiting background tasks.**
   `0.9.16` keeps them in the volume of the bundled RabbitMQ when `setup.sh` removes the
   containers, and they run after the start. So you need not wait until the queues are
   empty. A task that is already running is cut off after about ten seconds: let running
   exports finish and choose a quiet time. In tests, edits, invitations, password resets, an
   export, a project copy, an import and a webhook request that waited were all done after
   the upgrade, once each. Swarm was not tested for this; take the care
   that [the
   guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
   describes. An upgrade from `0.9.15` or older still loses waiting tasks.
   - **Codes are the exception.** Sign-in codes and codes for a changed address that were
     requested before the upgrade, or before any other restart of the API, stop working,
     also those already delivered, because the API empties the cache when it starts
     ([#723](https://github.com/szymczag/hangar/issues/723)). Request a new code. If
     the email with such a code was still waiting, it is normally not sent, and the worker
     log says `it is no longer valid`. `0.9.16` empties the cache in the same way.

2. **Expect lines in the worker log that were not there before.** They do not mean that
   something new is broken: such errors happened before without a line, or without the
   name of the task.
   - If you have alerts on the word `ERROR` or on the number of lines, check them after
     the upgrade.
   - A task that succeeds adds no line: 50 of them wrote 100 lines before and after. Each
     of the workers' events above appears twice, as plain text and as JSON. The lines
     about email that is not sent and about queues exist only as JSON. If you leave JSON
     lines out, you do not see them.
   - An attempt that will be repeated is not logged, only the last one. A message that
     `external-worker` cannot run appears in the log of `worker` too, because RabbitMQ
     passes it on.
   - After a hard time limit, the line that names the task comes with about 45 further text
     lines (`Exception ignored in ...`). They have no data of the task.
   - While RabbitMQ is stopped, each attempt to connect leaves a line; there is a wait
     between them. A worker that starts while its virtual host is missing tries several
     times a second, and writes the same line at most once a minute.
   - With a RabbitMQ of your own whose user has no rights to the queue `external` or
     `bulk`, `worker` now names the queue and the missing rights every five minutes
     ([#782](https://github.com/szymczag/hangar/issues/782)). Webhooks and exports do not
     run then. Until now, a scheduled task failed instead. Only RabbitMQ 4.2.7, 4.3.1 and
     later refuse this check. With older ones, such as the bundled 3.13.6, the line does
     not appear. There `external-worker` stops at its next start with
     `Unrecoverable error: AccessRefused`, which names the queue. If tasks wait in the
     queue, `worker` writes that no worker reads it and advises to start the external
     worker. That does not help here: give the user the rights first. The
     [`0.9.16` notes](hangar-v0.9.16.md#migrations-and-compatibility) say how to check
     them.
   - After a wrong `RABBITMQ_PASSWORD`, every worker that stops now names the reason, for
     example `Unrecoverable error: AccessRefused (ACCESS_REFUSED ...)`. The advice of the
     `0.9.16` notes to look only in the log of `beat-worker` applies to `0.9.16`.

3. **Email that waits for its next attempt is a waiting task.** It is a message in
   RabbitMQ that `worker` already holds, so it counts under `messages_unacknowledged` for
   `celery`. It takes no worker process, does not hold up other tasks and survives a
   restart. The codes themselves do not survive a restart of the API, see note 1.
   - Each waiting email takes a little memory. With 300 waiting invitations, `worker` used
     684 MB instead of 511 MB just before, and RabbitMQ 105 MB instead of 97 MB. Larger
     numbers were not tried.
   - **Even a short silence of the mail server can delay a sign-in code by almost nine
     minutes.** In a test the server took connections but did not answer for 105 seconds.
     Codes requested at the start of that time arrived after 520 seconds, with their last
     attempt: the first two met the silent server, and the three after them were skipped. A
     code is valid for only 600 seconds. The way out: **request a new code** when the server
     answers again. It arrived within seconds, and the old one was then not sent. Password
     resets, codes for a changed address and activation notices have the same schedule.
   - **A mail server that takes the connection and never answers** is worse than one that
     refuses: each attempt keeps a process of `worker` busy until the time-out, 30 seconds
     by default. After a time-out, Hangar now leaves that server alone for three minutes or
     until an email gets through. Account email that comes due in that time goes to its next
     wait. In tests with 9 or 240 emails waiting and a server silent for up to four minutes,
     an edit was in the history after 0.2 seconds in the median; one or two edits per test
     were late, by at most 31 seconds. Without this rule, 120 waiting emails delayed another
     task by about 15 minutes, converted to normal speed from a test that ran 15 times
     faster. With the rule, the longest delay in such faster tests, with a time-out of 2
     seconds, was 7.4 seconds as measured, before the last change to this code.
   - **Some email still keeps a process busy during such a silence:** the first two and the
     last attempt of a sign-in code, a code for a changed address, a password reset or an
     activation notice, because somebody waits for it, and every attempt of an unencrypted
     work item notification. Many of them at once can still delay other tasks of `worker`.
     Every time an attempt finds the server still silent, other tasks can be late by about
     one time-out.
   - **A server that answers only some connections delays large batches of invitations.** In
     a test with one in five connections silent, half of 240 invitations arrived within
     about 70 minutes and the slowest after about three hours. These times are converted to
     normal speed from a test that ran 15 times faster. Five were given up; send such
     invitations again when the server is healthy. An invitation whose last attempt falls
     into a silence is given up too.
   - On Compose and Swarm you can add a lower `EMAIL_SMTP_TIMEOUT_SECONDS` to `plane.env`.
     An upgrade removes that line, so add it again after each one
     ([#795](https://github.com/szymczag/hangar/issues/795)).

4. **With `EMAIL_DELIVERY_V2_ENABLED=1`**, which the chart sets when `mail.enabled` is
   `true`:
   - Unencrypted email that the server did not accept no longer counts as done. Its row
     has the status `failed_retryable` until the next attempt, and becomes
     `failed_permanent` if nobody tries again within 24 hours. The text of the email is
     still not stored.
   - Encrypted email is also tried again when the name of the mail server cannot be
     resolved.
   - The test email in God Mode now answers with an error when the mail server cannot be
     reached. Before, it said that the email was accepted. It still reports success after
     a final refusal, for example of the recipient
     ([#806](https://github.com/szymczag/hangar/issues/806)).
   - **With the SES API**, each attempt now makes one request. Before, the AWS client
     repeated a request up to four times on its own, so an email could arrive twice. A
     lost answer, a closed connection and a 5xx answer other than 503 are not sent again,
     because the email may have been accepted. Throttling, 408 and 503 are tried again.
     AWS does not promise that a 503 had no effect, so a second copy is then possible but
     unlikely.

No migration. This release adds no database, `ext` or license migration compared with
`0.9.16`. It adds no background task and changes no task's arguments, so the API and the
workers can be replaced in any order and need not be stopped first. While old workers
still run:

- email they handle is still lost when the mail server is unreachable;
- with `EMAIL_DELIVERY_V2_ENABLED=1`, unencrypted email that a new worker offered to the
  mail server without success is lost if an old worker gets the next attempt: it takes the
  row in `failed_retryable` for finished. This includes work item notifications. So upgrade
  while the mail server is reachable;
- a code for a changed address that the API of `0.9.16` created is sent by the first
  attempt only, because a later one cannot check it;
- the notice about an address that was changed through the API of `0.9.16` does not say
  which address can be used to log in.

No new setting: `plane.env`, the chart's values, the Secrets and the installers'
questions are those of `0.9.16`, and so are the Compose file and the chart's templates.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so
every image digest changes. Of the application code, `api`, `web` and `space` change; the
workers use the `api` image, and `live` and `admin` only get rebuilt shared packages. The
all-in-one image bundles all of them.

Upgrade from `0.9.16` or a candidate of `0.9.17`. The installers pick `0.9.17` on their own
as the latest stable release, but an older script refuses a newer release than its own, so
on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.17`, verifies it and changes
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
3. Let running exports finish, as note 1 describes. Then run `./setup.sh upgrade`, as the
   owner of `plane-app/` or as root. It picks `0.9.17`, the latest stable release.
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

Use the `v0.9.17` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.17`. The values need no change.

From `0.9.17-rc.2`, only the release notes, the in-app release notes and the guides change.
`0.9.17-rc.1` does not have the later loading of the editor, the fix for missing pictures
and the message about refused queues.

Upgrading from a release older than `0.9.16`, including `0.9.16-rc.1`, also brings what
the [`0.9.16` notes](hangar-v0.9.16.md) and the releases before it describe; read them
first. From `0.9.15` or older on Compose, let the background tasks finish before the
upgrade, as they say. From `0.9.12` or older, an external PostgreSQL needs the `ALTER ROLE`
command that the [`0.9.13` notes](hangar-v0.9.13.md) describe.

Product version is `v0.9.17`, Git tag `hangar-v0.9.17`, Helm chart
version `0.9.17`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.17`.

## Known limitations and rollback

**Tested on the release candidates.** The published `0.9.17-rc.1` and `0.9.17-rc.2`, which
has this release's code, were tested on one complete Compose installation with 16 cores,
one API process and synthetic data. It ran with Podman and podman-compose 1.3.0, not with
Docker. The installation went from `0.9.16` to each candidate and back to `0.9.16`, and
also from the first candidate to the second. The email tests below ran on `0.9.17-rc.1`
unless they say otherwise.

- **Upgrade and rollback.** With `setup.sh`, all upgrades and rollbacks worked without a
  migration, and the containers ran the published images. From the start of the command
  until Hangar was ready it took 56 to 72 seconds. In `plane.env`, only `APP_RELEASE`
  changed, and lines that the template does not list were removed
  ([#795](https://github.com/szymczag/hangar/issues/795)).
- **Waiting tasks.** Tasks of every kind waited during three upgrades from `0.9.16`, one
  with `EMAIL_DELIVERY_V2_ENABLED` off and two with it on, and during the rollback from
  `0.9.17-rc.2`. All were done once each, among them a Todoist import and an encrypted email
  in the upgrades with the setting on. A waiting sign-in code was sent in these tests
  because a worker reached the mail server before the API had emptied the cache. In the
  upgrade from the first candidate to the second, the mail server was not reachable at
  first, and the codes were not sent, as note 1 says.
- **Loading the editor and the charts later**, on `0.9.17-rc.2`. While the editor's file was
  held back or missing, no typed text was lost, and a work item could be saved. When the
  file was missing, the message appeared without a reload, and in Chromium and Firefox
  Refresh brought the editor back. Creating and editing with tables, pictures and mentions,
  comments, stickies, charts, a page typed by two people, a guest and a published board
  worked in Chromium as on `0.9.17-rc.1`. In Firefox this pass was not completed.
- **Missing pictures and old tabs.** With the picture missing, `0.9.17-rc.2` kept the page
  and the typed comment. A tab of `0.9.17-rc.1`, whose code for this is that of `0.9.16`,
  reloaded and lost it. Tabs that stayed open over an upgrade or the rollback kept a typed
  comment and could send it, as long as the page did not reload.
- **Refused queues.** With RabbitMQ 4.3.1, the log named each queue to which the user had no
  rights, and no error came when the rights were there. With the bundled 3.13.6 it was as
  note 2 says.
- **Email.** Nine kinds of account email arrived exactly once after the mail server had
  refused connections or refused for the moment, its name had not resolved, or it had
  dropped connections or stayed silent. With `EMAIL_DELIVERY_V2_ENABLED=1`, not every fault
  was tried with every kind. After a final refusal, none was tried again.
  Withdrawn, accepted and expired invitations, a replaced code, a reset after a password
  change and notices that were no longer true were not sent. On `0.9.17-rc.2`, all nine kinds
  arrived once after refused connections and after 85 seconds of silence, without a restart
  of the API in between.
- **Many waiting emails.** 300 invitations waited, and `worker` was restarted in the middle.
  240 more waited through a silent server, a stop of RabbitMQ and a rollback to `0.9.16`
  with `EMAIL_DELIVERY_V2_ENABLED` off. All of them arrived, none twice.
- **The schedules** at normal speed: the short one took 7 minutes and 41 seconds for its six
  attempts. The long one was followed for about 45 minutes, not to its end.
- **Worker log.** Failed and unknown tasks, a broken message, both time limits, a lost
  process, a stopped RabbitMQ, a wrong password and a missing virtual host each left the
  lines that these notes describe. More than 340 values of each test, such as addresses,
  codes and message texts, did not appear in the logs of the API and the workers.
- **Opening a project** took 32 API requests in every load, instead of 33 or 43.
- **Speed and memory** of the server: `0.9.17-rc.1` was at the level of `0.9.16`, and
  `0.9.17-rc.2` at that of `0.9.17-rc.1`, for lists, boards, edits, delays under load and the
  memory of the workers.
- **Regression scripts.** On both candidates 163 checks passed and 5 failed, the same five as
  on `0.9.16`. Three concern live collaboration: the merged text after a guest reloads the
  page, and two checks of how a forced close of the connection is answered. Two concern
  published boards: a signed-in upvote and an emoji reaction. Separate checks passed: a pass
  through the interface in a browser, a public board, 16 uploads at once, and an export with
  its signed download link.

**Tested only in a development environment**, with synthetic data:

- **SES API**, against a local test server that closed the connection, answered late or
  answered with errors: one request each time.
- **A mail server that answers only some connections**, everything 15 times faster than
  normal. With one in five connections silent, all of 60 invitations and 543 sign-in codes
  arrived, 95% of the codes within 7 seconds as measured, not converted to normal speed.
  Note 3 has the result for 240 invitations.
- **The long schedule** until emails were given up, with shortened waits.

**On Kubernetes**, images and the chart built from the code of `0.9.17-rc.2` passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the network
rules, upgrades to the same chart with a changed value and uninstalls it.

The figures in these notes come from these tests, on shared machines, mostly once per case.
They are measurements, not a promise: yours depend on your data and hardware.

**Not tested yet:** Safari itself and a screen reader with the parts that load later; the
long schedule to its 19th attempt in real time; more than 300 waiting emails; a mail
server that needs a login or TLS, and a wrong password for it; an email whose connection
breaks after it was handed over, and a mail server that answers only some connections, on
a complete installation; the real SES API; Docker, Swarm and a running all-in-one image;
and on Kubernetes, the upgrade from `0.9.16` and the rollback to it.

Known problem, new in this release:

- In WebKit, and so possibly in Safari, Refresh may not bring back a part of the page that
  could not be loaded, even when its file is there again. If the message comes back after
  Refresh, open the page in a new tab. Other browsers in the test, Chromium and Firefox,
  recovered with Refresh ([#808](https://github.com/szymczag/hangar/issues/808)).

Known problems, not new in this release:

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
  log quickly, about 470 KB in 40 seconds, mostly as on `0.9.16`.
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
  as on `0.9.16`; the edit is stored.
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

**Rolling back to `0.9.16`** needs no schema change, no worker stop and no change to
`plane.env` or the values. `0.9.16` understands the tasks of this release and reads the
same queues, and on Compose it keeps the waiting ones. Only email that waits for another
attempt needs care:

- **With `EMAIL_DELIVERY_V2_ENABLED=1`**, `0.9.16` does not send email that was already
  offered to the mail server. It takes the row in `failed_retryable` for finished, and
  nothing in the log says so. The same holds for a work item notification that waits for its
  next attempt. The rows stay in that status; after a later upgrade they become
  `failed_permanent`, and the email is not sent then either. Email whose every attempt was
  skipped, because the server had been silent shortly before, has no row yet. `0.9.16` does
  send it, once: invitations, "added to a project" and the notices about a changed address or
  a deactivated account.
- **Without it**, `0.9.16` sends it once at the planned time, without checking that a code
  is still valid or an invitation still open. If the mail server is still unreachable, the
  email is lost.

So go back when the mail server is reachable and the waiting email is out. On Compose,
the command in [the
guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
shows `messages_unacknowledged` for `celery`; that number also counts other tasks that
wait for a set time, such as the cleanup after an upload. If you cannot wait, send open
workspace invitations again afterwards, and withdraw project invitations and invite the
addresses again. People can request a new code or password reset themselves. Codes
requested before the rollback stop working in any case, as in an upgrade.

- **Compose:** run `HANGAR_RELEASE=v0.9.16 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.16 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.16`.
- **All-in-one image:** name the `v0.9.16` image, because the `stable` tag now points to
  `0.9.17`.

A rollback changes no data in the database. It brings back email that is lost when the
mail server is unreachable, the workers' silence about failed tasks, the additional
requests when a project is opened and the larger downloads. The release check in this
release's script never refuses an older release.

Rolling back further, to `0.9.15`, works as the
[`0.9.16` notes](hangar-v0.9.16.md#known-limitations-and-rollback) describe: on Compose,
`0.9.15` never sees the tasks that still wait. Rolling back to `0.9.17-rc.2`, `0.9.17-rc.1`,
`0.9.16-rc.1`, `0.9.15-rc.1`, `0.9.14-rc.1`, `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`,
`0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`,
`0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`,
`0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are superseded.
