## Security and privacy

`0.9.17` tries email again when the mail server is unreachable, lets the workers say why
a task failed or why they stopped, and opens a project with fewer requests. These notes
cover everything it brings compared with `0.9.16`. This is its first release candidate.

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
- A final refusal (5xx), such as a wrong password, is not tried again.
- If the connection breaks after the email was handed over, it may have arrived. Account
  email is then not sent again, so nobody gets a code twice.
- Before every attempt, Hangar checks that an email of the second row is still true. An
  invitation that was withdrawn, answered, has expired or was sent again is not sent. Nor
  is "added to a project" when the person was removed, or the deactivation notice when
  the account is active again.
- After six attempts, invitations and notices wait 10 minutes and then up to 15 minutes
  each time. These waits differ at random, so that many emails do not come due together.
- Account email that is given up leaves one line in the worker log. It starts with
  `Account email not sent` and names the task and the kind of error. With
  `EMAIL_DELIVERY_V2_ENABLED=1` there are also lines that start with `Clear email` or
  `Encrypted email` and name the outbox row.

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
reload. A module that was archived and restored in another session appears without one.

Read these notes before you upgrade from `0.9.16`:

1. **On Compose, this is the first upgrade that keeps the waiting background tasks.**
   `0.9.16` keeps them in the volume of the bundled RabbitMQ when `setup.sh` removes the
   containers, and they run after the start. So you need not wait until the queues are
   empty. A task that is already running is cut off after about ten seconds: let running
   exports finish and choose a quiet time. Swarm was not tested for this; take the care
   that [the
   guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
   describes. An upgrade from `0.9.15` or older still loses waiting tasks.

2. **Expect lines in the worker log that were not there before.** They do not mean that
   something new is broken: such errors happened before without a line.
   - If you have alerts on the word `ERROR` or on the number of lines, check them after
     the upgrade.
   - A task that succeeds adds no line: 50 of them wrote 100 lines before and after. Each
     event appears twice, as plain text and as JSON, as before.
   - An attempt that will be repeated is not logged, only the last one. A message that
     `external-worker` cannot run appears in the log of `worker` too, because RabbitMQ
     passes it on.
   - While RabbitMQ is stopped, each attempt to connect leaves a line; there is a wait
     between them. A worker that starts while its virtual host is missing tries several
     times a second, and writes the same line at most once a minute.
   - After a wrong `RABBITMQ_PASSWORD`, every worker that stops now names the reason, for
     example `Unrecoverable error: AccessRefused (ACCESS_REFUSED ...)`. The advice of the
     `0.9.16` notes to look only in the log of `beat-worker` applies to `0.9.16`.

3. **Email that waits for its next attempt is a waiting task.** It is a message in
   RabbitMQ that `worker` already holds, so it counts under `messages_unacknowledged` for
   `celery`. It takes no worker process, does not hold up other tasks and survives a
   restart.
   - Each waiting email takes a little memory in RabbitMQ and in `worker`. In a test,
     about 300 waited while other tasks ran at once. The memory was not measured, and
     larger numbers were not tried.
   - **A mail server that takes the connection and never answers** is worse than one that
     refuses: each attempt keeps a process of `worker` busy until the time-out, 30 seconds
     by default. After a time-out, Hangar now leaves that server alone for three minutes or
     until an email gets through. Account email that comes due in that time goes to its next
     wait. In a test 15 times faster than normal, with a time-out of 2 seconds, 120 waiting
     emails and 4 processes, another task was at most 2.7 seconds late, instead of 61
     seconds without this rule, which is about 15 minutes converted to normal speed. The
     longest delay measured in these tests was 7.4 seconds: 240 emails,
     `EMAIL_DELIVERY_V2_ENABLED=1` and a server that stayed silent until all of them were
     given up. That run was made before the last change to this code. The delays in seconds
     are as measured in the faster test, not converted.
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
     reached. Before, it said that the email was accepted.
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
- with `EMAIL_DELIVERY_V2_ENABLED=1`, unencrypted email that a new worker tried and that
  waits for its next attempt is lost if an old worker gets that attempt: it takes the row
  in `failed_retryable` for finished. This includes work item notifications. So upgrade
  while the mail server is reachable;
- a code for a changed address that the API of `0.9.16` created is sent by the first
  attempt only, because a later one cannot check it;
- the notice about an address that was changed through the API of `0.9.16` does not say
  which address can be used to log in.

No new setting: `plane.env`, the chart's values, the Secrets and the installers'
questions are those of `0.9.16`, and so are the Compose file and the chart's templates.

Each release builds all seven Hangar images afresh with refreshed Alpine packages, so
every image digest changes. Of the application code, `api` and `web` change; the workers
use the `api` image. The all-in-one image bundles all of them.

Upgrade from `0.9.16`. This is a release candidate, so the installers do not pick it on
their own, and the `0.9.16` script refuses a newer release than its own. On Compose and
Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.17-rc.1 ./setup.sh update-script`. It downloads and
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
3. Let running exports finish, as note 1 describes. Then run
   `HANGAR_RELEASE=v0.9.17-rc.1 ./setup.sh upgrade`, as the owner of `plane-app/` or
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

Use the `v0.9.17-rc.1` all-in-one image, or on Kubernetes run `helm upgrade` with
`--version 0.9.17-rc.1`. The values need no change.

Upgrading from a release older than `0.9.16`, including `0.9.16-rc.1`, also brings what
the [`0.9.16` notes](hangar-v0.9.16.md) and the releases before it describe; read them
first. From `0.9.15` or older on Compose, let the background tasks finish before the
upgrade, as they say. From `0.9.12` or older, an external PostgreSQL needs the `ALTER ROLE`
command that the [`0.9.13` notes](hangar-v0.9.13.md) describe.

Product version is `v0.9.17-rc.1`, Git tag `hangar-v0.9.17-rc.1`, Helm chart
version `0.9.17-rc.1`, and OCI chart
`ghcr.io/szymczag/charts/hangar:0.9.17-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.17`. `0.9.16` stays the current
stable release, and the installers and the all-in-one `stable` tag keep
choosing it unless you name this release.

**Tested before this candidate.** Each change was tested on its own, with automated
tests in a development environment and synthetic data:

- **Email.** A real worker with the production settings, RabbitMQ and a mail server that
  first had no name, then refused connections and then refused each recipient once: a
  sign-in code, a password reset, a workspace and a project invitation and a work item
  notification each arrived exactly once, with `EMAIL_DELIVERY_V2_ENABLED` off and on.
- **The long schedule**, with shortened waits. 300 invitations and a few other emails
  waited while the mail server was away, and another task still ran at once. After a
  restart of the worker every email arrived exactly once. Withdrawn and answered
  invitations, a replaced link and the email to a removed member were not sent.
- **A silent mail server**, with a real worker of 4 processes and RabbitMQ, everything 15
  times faster than normal. 240 emails waited while the server refused connections and then
  went silent: another task was at most 3.1 seconds late, and every email arrived exactly
  once when the server was back. With one in five connections silent, all of 60 invitations
  and 543 sign-in codes arrived, 95% of the codes within 7 seconds. The seconds are as
  measured, not converted to normal speed.
- **SES API**, against a local test server that closed the connection, answered late or
  answered with errors: one request each time.
- **Worker log.** All five workers with the production settings and RabbitMQ, with a
  failing task, an unknown task, a time limit, a stopped broker and a wrong password.
  None of the marked values in arguments, messages and errors appeared in the log.
- **Opening a project**, in a browser with the builds before and after side by side: 27
  first loads as member, guest and workspace admin, with slow and failing answers, showed
  the same page text.

The figures in these notes come from the same tests, on a shared machine. They are
measurements, not a promise: yours depend on your data and hardware.

**Not tested yet:** these changes together on a complete installation; an upgrade from
`0.9.16` to the new images with `setup.sh`, also with waiting tasks; the rollback with
waiting email; the long schedule in real time; the memory that many waiting emails take;
a silent mail server at normal speed; the real SES API; Docker, Swarm, a running
all-in-one image and a running Kubernetes cluster. In the test of `0.9.16-rc.1`, tasks
that waited in `0.9.16-rc.1` were all done after its files were installed again. The stack
test of this published candidate goes into the `0.9.17` notes.

Known problems, not new in this release:

- Opening a project by its link can show "Project not found" while the user's role is
  still loading, for example on a slow connection. The project opens by itself as soon as
  the role is known ([#790](https://github.com/szymczag/hangar/issues/790)).
- With a RabbitMQ of your own whose user has no rights to the queues `external` and
  `bulk`, a check that runs every five minutes fails instead of naming the missing rights.
  Webhooks and exports do not run then either; the [`0.9.16`
  notes](hangar-v0.9.16.md#migrations-and-compatibility) say how to check the rights
  ([#782](https://github.com/szymczag/hangar/issues/782)).
- `./setup.sh upgrade` removes lines from `plane.env` that the release's template does not
  list, such as `EMAIL_SMTP_TIMEOUT_SECONDS` or `TODOIST_IMPORT_WORKER_CONCURRENCY`. Their
  defaults then apply. The old file stays as `plane.env.bak`; add the lines again before
  the start ([#795](https://github.com/szymczag/hangar/issues/795)).
- An unencrypted email with an analytics export, and the unencrypted notice that a webhook
  was turned off, are lost if the mail server cannot be reached when Hangar sends them.
  Start the export again, and look in the workspace settings for webhooks that are off
  ([#801](https://github.com/szymczag/hangar/issues/801)).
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

- **With `EMAIL_DELIVERY_V2_ENABLED=1`**, `0.9.16` does not send it. It takes the row in
  `failed_retryable` for finished, and nothing in the log says so. The same holds for a
  work item notification that waits for its next attempt. The rows stay in that status;
  after a later upgrade they become `failed_permanent`, and the email is not sent then
  either.
- **Without it**, `0.9.16` sends it once at the planned time, without checking that a code
  is still valid or an invitation still open. If the mail server is still unreachable, the
  email is lost.

So go back when the mail server is reachable and the waiting email is out. On Compose,
the command in [the
guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
shows `messages_unacknowledged` for `celery`; that number also counts other tasks that
wait for a set time, such as the cleanup after an upload. If you cannot wait, send open
workspace invitations again afterwards, and withdraw project invitations and invite the
addresses again. People can request a new code or password reset themselves.

- **Compose:** run `HANGAR_RELEASE=v0.9.16 ./setup.sh upgrade` and `./setup.sh start`.
- **Swarm:** run `HANGAR_RELEASE=v0.9.16 ./swarm.sh upgrade`.
- **Kubernetes:** run `helm upgrade` with `--version 0.9.16`.
- **All-in-one image:** use the `v0.9.16` image, which the `stable` tag still points to.

A rollback changes no data in the database. It brings back email that is lost when the
mail server is unreachable, the workers' silence about failed tasks and the additional
requests when a project is opened. The release check in this release's script never
refuses an older release.

Rolling back further, to `0.9.15`, works as the [`0.9.16`
notes](hangar-v0.9.16.md#known-limitations-and-rollback) describe: on Compose, `0.9.15`
never sees the tasks that still wait. Rolling back to `0.9.16-rc.1`, `0.9.15-rc.1`,
`0.9.14-rc.1`, `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`,
`0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`,
`0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is
not supported, because they are superseded.
