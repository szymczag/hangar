## Security and privacy

`0.9.16` gives webhooks, exports and other slow background work a worker of its
own, limits how many processes the workers start, and keeps waiting background
tasks when RabbitMQ restarts on Compose. History, notifications and sign-in codes no
longer wait for slow webhook receivers. In return, webhooks themselves can arrive
later than before. Hosts with many CPU cores need less memory, small hosts more. These
notes cover everything it brings compared with `0.9.15`. It has the code of its release
candidate, `0.9.16-rc.1`.

Sign-in, permissions and the interface do not change. Two things concern access:

- **The new worker gets the credentials of `worker`** that its tasks need. In the
  chart these are the Secrets for the application, the database, the cache, the
  queue, Live and object storage. Webhook requests now leave from this worker, so
  firewall and egress rules have to allow it; see note 3.
- **On Compose, RabbitMQ now keeps its password.** Changing `RABBITMQ_PASSWORD`
  only in `plane.env` locks the API and the workers out; see note 5.

## Migrations and compatibility

**Slow webhooks and exports have a worker of their own.** Webhook requests, link
titles, Google Calendar, exports, project copies and the scheduled deletes now run in
a new worker, `external-worker`. Before, they shared the processes of `worker`. When a
webhook receiver answered slowly, history entries, notifications and mail such as
sign-in codes could wait for it. There is one exception: a task that has waited for six
hours moves to `worker` and can delay the rest there.

The release candidate was compared with `0.9.15` on one installation with 16 CPU cores
and synthetic data: 60 edits in 30 seconds, two webhooks, two exports of 10,000 work
items and a sign-in code every two seconds. The figures say how late things arrived, in
seconds, median / longest:

| Receivers    | Release  | Processes | History     | Notifications | Sign-in codes | Webhooks     |
| ------------ | -------- | --------- | ----------- | ------------- | ------------- | ------------ |
| 1 s          | `0.9.15` | 16        | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.1     | 0.1 / 0.1    |
| 1 s          | `0.9.15` | 4         | 2.3 / 8.3   | 4.1 / 10.8    | 2.6 / 7.2     | 8.9 / 15.4   |
| 1 s          | `0.9.16` | 4 + 4     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.1     | 7.7 / 14.2   |
| 1 s          | `0.9.16` | 4 + 2     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.2     | 42.9 / 58.5  |
| 5 s          | `0.9.15` | 16        | 1.4 / 6.3   | 3.5 / 8.3     | 1.7 / 5.0     | 5.6 / 11.5   |
| 5 s          | `0.9.15` | 4         | 15.2 / 24.8 | 19.0 / 30.9   | 14.7 / 23.4   | 71.7 / 132   |
| 5 s          | `0.9.16` | 4 + 4     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.1     | 71.1 / 131.5 |
| 5 s          | `0.9.16` | 4 + 2     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.1     | 161 / 293    |
| 5 s          | `0.9.16` | 4 + 16    | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.2     | 4.8 / 11.0   |
| never answer | `0.9.15` | 16        | 12.4 / 26.4 | 13.4 / 27.4   | 13.0 / 26.5   |              |
| never answer | `0.9.15` | 4         | 15.5 / 29.2 | 17.5 / 30.7   | 15.0 / 28.4   |              |
| never answer | `0.9.16` | 4 + 4     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.1     |              |
| never answer | `0.9.16` | 4 + 2     | 0 / 0       | 0.1 / 0.1     | 0.1 / 0.2     |              |

"4 + 2" means 4 processes in `worker` and 2 in `external-worker`. By default, a host
with 16 cores runs 16 on `0.9.15` and 4 + 4 now, and a host with 4 cores runs 4 and
4 + 2. The host with 4 cores was imitated: the processes were limited, not the cores.

So on `0.9.16`, history, notifications and sign-in codes stayed on time in every run.
With two receivers that never answer, they were up to 27 seconds late on `0.9.15` even
with 16 processes. No webhook request was lost, but slow receivers delay other webhooks more
than before; see note 4.

The speed of the interface is that of `0.9.15` within a few percent. Each release was
measured twice with one API process: small requests, work item lists, boards, the
Gantt view, single edits and eight people editing at once. Views filtered by two
labels and the eight parallel editors were 2 to 6% slower on the candidate, and saving
a long description took 60 and 64 ms instead of 57 and 59. The machine was shared with
other work, which can cause differences of this size. An earlier pair of runs of the
candidate was disturbed by that work, so it was discarded and repeated.

**Waiting background tasks survive a restart on Compose.** `./setup.sh stop`,
`restart` and `upgrade` no longer lose the tasks that wait in the bundled RabbitMQ
([#778](https://github.com/szymczag/hangar/issues/778)). The upgrade from `0.9.15`
still loses them; see note 1.

**Large hosts need less memory, small hosts more.** `worker` no longer starts one
process per CPU core without a limit, but at most 4, and `mail-worker` at most 2. On
small hosts this saves nothing, and the new worker needs memory of its own; see note 2.

Deliveries that are still queued for a webhook that is off are skipped. They are not
sent later, and only the worker's log shows them, as `delivery skipped`. Hangar turns
a webhook off when a delivery has failed six times.

Google Calendar events of workshops are written more reliably:

- a workshop edited while Google answers is written again with the new data. If that
  call fails, the edit no longer takes over the waiting time after the failure;
- if a worker stops after Google created an event but before Hangar recorded it,
  cancelling the workshop now withdraws the event.

Read these notes before you upgrade from `0.9.15`:

1. **On Compose, let the background tasks finish before this upgrade.** `0.9.15`
   loses the tasks that still wait when its RabbitMQ container is removed. History
   entries, notifications, emails or webhook requests can then be missing; the edits
   themselves are saved. On Compose, this is the last upgrade that loses them.
   - At a quiet time, wait for running exports to finish: the numbers below do not
     count them. Then run this in the folder that contains `plane-app/`, as its owner
     or as root, with `docker-compose` where only that is installed:

     ```bash
     docker compose -f plane-app/docker-compose.yaml --env-file plane-app/plane.env \
       exec plane-mq rabbitmqctl -q list_queues -p plane \
       name messages_ready messages_unacknowledged
     ```

     Go on when both numbers are 0 for `celery`, `email` and `imports`, the queues of
     `0.9.15`, and ignore the others. If you changed `RABBITMQ_VHOST`, use it in place
     of `plane`. With podman-compose 1.3.0, and seen only there, this form fails with "No
     such file or directory": run it inside `plane-app/` with
     `-f docker-compose.yaml --env-file plane.env`.

   - This can take a while. The cleanup after an upload waits 11 minutes, and for
     some images from old releases about an hour. A webhook request that its receiver
     does not answer is tried again up to five times, up to ten minutes apart.
   - If you do not wait, an export that is lost stays "queued" in the list for good:
     start it again. A lost project copy starts again by itself, normally within about 10
     minutes once Hangar runs again. Until it is finished, other copies with work items
     in that workspace are refused.
   - Swarm uses the same Compose file but was not tested for this, so take the same
     care there: run the `rabbitmqctl` command with `docker exec` in the `plane-mq`
     container on the node that runs it. The volume belongs to that node, so also after
     this upgrade the tasks are kept only while `plane-mq` stays there.
   - Your own RabbitMQ (`AMQP_URL`), the all-in-one image, which always uses one, and
     Kubernetes do not lose these tasks.

2. **Check the memory.** The new worker takes about 250 MB with 2 processes and 390
   MB with 4 when idle. For all idle workers on Compose, where all four of them run,
   that means:

   | Host     | `0.9.15`       | This release   |
   | -------- | -------------- | -------------- |
   | 2 cores  | about 745 MB   | about 990 MB   |
   | 16 cores | about 2,735 MB | about 1,265 MB |

   So a small host needs about 250 MB **more**. The row for 16 cores was measured with
   the release candidate. The row for 2 cores is added up from earlier measurements of
   the single workers. Busy workers need more: under the load above, all workers on 16
   cores together reached about 4,300 MB on `0.9.15` and 2,770 MB now. The figures under
   load leave out memory that processes share, the idle ones include it, so do not
   subtract one from the other. Large exports and project copies now use memory in
   `external-worker`.

3. **There is one more service to run.**
   - **Compose and Swarm** get the service `external-worker` with the upgrade. If you
     keep a Compose file of your own, add both the service and
     `EXTERNAL_QUEUE_ENABLED: "1"`, or neither. With neither, `worker` does
     everything, as before.
   - **The all-in-one image** starts it as one more process in the same container.
   - **Kubernetes** gets one more Deployment, which requests 100m CPU and 512Mi of
     memory. The chart's own network policy covers it. If you added network, egress
     or firewall rules for `app.kubernetes.io/component: worker`, for example to
     reach a webhook receiver, add `external-worker` to them.
   - **With a RabbitMQ of your own, check the rights of its user before you upgrade.**
     It must be allowed to configure, write and read the queues and exchanges
     `external` and `bulk`, and to write to the default exchange (`amq.default`).
     `0.9.15` needs the last one too. A user with full rights on the virtual host needs
     no change. To check, run `rabbitmqctl list_permissions -p <virtual host>` on the
     broker: the three patterns (configure, write, read) must match these names, and
     `.*` matches all. Without these rights, RabbitMQ answers `ACCESS_REFUSED`:
     webhook requests and exports are not queued, and `external-worker` cannot read
     them.
   - If you watch the queues, add these two. While tasks wait there and no worker
     reads them, the log of `worker` says so every five minutes.
4. **Webhooks can arrive later, also on hosts with 4 cores.** `external-worker` starts
   one process per two cores, from 2 to 4, so at most 4 webhook requests run at once,
   and only 2 on a host with 4 cores.
   - **Slow receivers.** In the table above, webhooks to receivers that take 5 seconds
     were 71 instead of 6 seconds late (median) with the defaults for 16 cores, and 161
     instead of 72 with those for 4 cores. With receivers that take 1 second, it was 8
     instead of 0.1, and 43 instead of 9.
   - **One receiver that never answers delays all other webhooks** by minutes under load,
     until Hangar turns the dead webhook off after a delivery has failed six times. In
     the test, the requests to a healthy receiver next to a dead one were 221 seconds late
     (median; longest 418) with 4 + 4 processes, and 43 (longest 69) on `0.9.15` with 16.
     Turn off webhooks whose receiver no longer exists.
   - **What to do.** Raise `EXTERNAL_WORKER_CONCURRENCY`. You need more processes than
     requests per second times the seconds a receiver takes to answer. With 16, webhooks
     were as fast as on `0.9.15` with 16 processes, also next to the dead receiver. That
     took about 880 MB more memory when idle. Under load, `external-worker` alone reached
     about 2,630 MB instead of 1,690 MB. The chart's memory limit for it is `2Gi`, so raise
     `externalWorker.resources.limits.memory` too.

   These settings give the number of processes:

   | Worker            | Setting                       | Chart value                  | Default                   |
   | ----------------- | ----------------------------- | ---------------------------- | ------------------------- |
   | `worker`          | `CELERY_WORKER_CONCURRENCY`   | `worker.concurrency`         | One per core, up to 4     |
   | `external-worker` | `EXTERNAL_WORKER_CONCURRENCY` | `externalWorker.concurrency` | One per two cores, 2 to 4 |
   | `mail-worker`     | `EMAIL_WORKER_CONCURRENCY`    | `mail.worker.concurrency`    | One per core, up to 2     |
   - An empty value (`null` in the chart) means the default. A set value is used as it
     is, from 1 to 64. With anything else that worker does not start, and its log
     names the setting; the chart refuses the value before it installs anything.
   - **Check a changed `CELERY_WORKER_CONCURRENCY` before the restart.** With
     podman-compose 1.3.0, a wrong value kept the whole site down, because `web` waits for
     `worker`. Correct the value and run `./setup.sh restart`. This was not tested with
     Docker.
   - On Compose, change the value in `plane.env` and run `./setup.sh restart`. On
     Swarm run `./swarm.sh redeploy`. The all-in-one image takes the first two with
     `-e`; it has no mail worker. On Kubernetes run `helm upgrade`.
   - A `CELERY_WORKER_CONCURRENCY` or `EMAIL_WORKER_CONCURRENCY` that is already in
     your `plane.env` applies from now on.
   - The default counts the cores the container may run on. A CPU limit, in Compose or
     Kubernetes, does not lower it.
   - `mail-worker` sends only encrypted mail and repeated deliveries. If sign-in codes
     or password resets come late, raise `CELERY_WORKER_CONCURRENCY`.
   - Each busy process holds one database connection. With the defaults, all workers
     and the scheduler need up to 13, and up to twice that while Kubernetes replaces
     the Pods. During the upgrade from `0.9.15`, the old `worker` and `mail-worker` still
     open up to one connection per CPU core each. The database of the chart's
     evaluation profile accepts 97 for Hangar, and the API can use 80 of them during an
     upgrade, so set `api.databasePoolSize` to `10` there; the chart's evaluation example
     now does. The bundled database on Compose accepts 1,000.

5. **On Compose, the bundled RabbitMQ now keeps its data.** This was not tested on
   Swarm. There it holds only while `plane-mq` stays on the same node.
   - **Password.** Change `RABBITMQ_PASSWORD` only with [the rotation
     procedure](../../deployments/cli/community/README.md#rotating-the-database-and-rabbitmq-passwords).
     It also has the command for a password that was changed only in `plane.env`: the
     API and the workers then cannot log in, and opening the work item list, creating and
     editing fail with error 500. Look for `ACCESS_REFUSED` in the log of `beat-worker`.
     The log of `api` shows it only once somebody uses Hangar. The other four workers
     stop with exit code 1 and do not log the reason.
   - **User and virtual host.** `RABBITMQ_USER` and `RABBITMQ_VHOST` are read only at
     the first start. Do not change them on an existing installation. If you did change
     them later, put the old values back in `plane.env` and run `./setup.sh restart`.
   - **Backups.** Tasks that were waiting when a backup was taken run after you
     restore it. An email or a webhook request can then go out a second time.
   - **Old folders** of RabbitMQ stay in the volume and can add up: on the test
     installation, after many upgrades, they took about 270 MB. [The
     guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
     has a command that removes them.

No migration. This release adds no database, `ext` or license migration
compared with `0.9.15`. It adds no background task and changes no task's
arguments; it only sends some of them to the two new queues. So the API and the
workers can be replaced in any order, and the old workers need not be stopped first:

- the new `worker` still does the slow tasks that the API of `0.9.15` queued;
- an old `worker` does not see the tasks in `external` and `bulk`. They wait there
  until `external-worker` runs.

Webhook requests that were already waiting for another attempt before the upgrade
stay with `worker`.

New settings: on Compose and Swarm the upgrade adds the three settings of note 4 to
`plane.env`, empty unless you set them. The chart gains their three values and the
section `externalWorker` (`enabled`, `replicas`, `concurrency`, `resources` and
`pdb`). `externalWorker.enabled: false` gives the slow tasks back to `worker`. The
Secrets and the installers' questions are those of `0.9.15`.

Each release builds all seven Hangar images afresh with refreshed Alpine
packages, so every image digest changes. Of the application code, only `api`
changes; the workers use the same image. `web` changes only in its in-app release
notes. The all-in-one image bundles all of them.

Upgrade from `0.9.15` or `0.9.16-rc.1`. The upgrade runs no migration. The
installers pick `0.9.16` on their own as the latest stable release, but the
`0.9.15` script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.16`, verifies it and changes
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
3. Let the background tasks finish, as note 1 describes. Then run
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.16`,
   the latest stable release.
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

Use the `v0.9.16` all-in-one image, which the `stable` tag now also points to, or on
Kubernetes run `helm upgrade` with `--version 0.9.16`; the values need no change, but on
the evaluation profile set `api.databasePoolSize` as note 4 says. With `--reuse-values`,
Helm keeps the old values, which do not know `externalWorker`: the new worker is then
missing and `worker` does everything. Use `--reset-then-reuse-values` to get it.

From `0.9.16-rc.1`, take the same steps. Only the release notes, the in-app release
notes and the guides change, so notes 2 to 5 already apply to you. The bundled RabbitMQ
of the candidate already keeps waiting tasks over a stop and start, so you need not wait
for them; only let running exports finish. An upgrade from the candidate with waiting
tasks was tested; see "Waiting tasks" below.

Upgrading from a release older than `0.9.15`, including `0.9.15-rc.1`, also brings
what the [`0.9.15` notes](hangar-v0.9.15.md) and the releases before it describe;
read them first. From `0.9.12` or older, an external PostgreSQL needs the
`ALTER ROLE` command that the [`0.9.13` notes](hangar-v0.9.13.md) describe.

Product version is `v0.9.16`, Git tag `hangar-v0.9.16`, Helm chart version
`0.9.16`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.16`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.16-rc.1`, which has this
release's code, was tested on one Compose installation with 16 cores, one API process
and synthetic data. It ran with Podman and podman-compose 1.3.0, not with Docker. The
installation went from `0.9.15` to the candidate, back to `0.9.15` and to the candidate
again.

- **Upgrade and rollback.** With `setup.sh`, both upgrades and the rollback worked
  without a migration, and the containers ran the published images. From the start of the
  command until Hangar was ready it took 56 to 67 s. `plane.env` changed only in
  `APP_RELEASE` and the three settings of note 4, and a value of
  `EMAIL_WORKER_CONCURRENCY` that was already there was kept. After the rollback, edits,
  history, notifications, webhooks, exports, a project copy, a sign-in code and a Todoist
  import worked on `0.9.15`.
- **Waiting tasks.** The upgrade from `0.9.15` lost them, as note 1 says. On the
  candidate, tasks that waited in `celery`, `external` and `bulk` were all done once each
  after `stop` and `start` and after `restart`: history, notifications, mails, a sign-in
  code, a link title, an export and a project copy. A webhook request that waited for
  another attempt arrived after the restart. The same tasks were all done once each after
  an upgrade that started from the candidate: it removed the services and installed the
  files of the candidate again. A Todoist import that waited in `imports` and an
  encrypted email that waited in `email` were finished after that upgrade as well.
- **Going back and upgrading again.** `0.9.15` did not see the waiting tasks, and they ran
  after the second upgrade, as described below. Late webhook requests were not part of
  this. The commands in the guide that empty the queues were tested after the upgrade
  that started from the candidate, and worked as written: all five queues were empty, none
  of the old tasks ran later, and new work was done at once.
- **The new worker.** Link titles, exports, an analytics export, a project copy, the
  scheduled deletes and the calendar tasks, without Google, ran in `external-worker`.
  While it was stopped, history, notifications and mail went on, the log of `worker`
  named both queues, and the waiting tasks ran after the start. With
  `EXTERNAL_QUEUE_ENABLED: "0"` and without the new worker, `worker` did everything.
- **Webhooks.** The sixth failed attempt turned a webhook off and sent one email.
  Of 30 requests that were due when a webhook was turned off, 8 were sent and 22 skipped,
  each with a `delivery skipped` line in the log.
- **Settings.** Wrong numbers of processes were refused with the name of the setting, and
  correct ones gave that many processes.
- **RabbitMQ.** After a password change only in `plane.env`, the command in the guide
  repaired the login. The rotation of the database and RabbitMQ passwords worked as
  written, and the command for the old folders removed only those.
- **Regression scripts.** 163 checks passed and 5 failed, the same five as in the test for
  `0.9.15`. Three concern live collaboration: the merged text after a guest reloads the
  page, and two checks of how a forced close of the connection is answered. Two concern
  published boards: a signed-in upvote and an emoji reaction. Separate checks passed: a
  pass through the interface in a browser, a public board, where an upvote by click
  worked, 16 uploads at once, and an export with its signed download link.

**Tested before the release candidate.** Each change was tested on its own, with
automated tests in a development environment and synthetic data:

- **The new worker**, with real workers and RabbitMQ. An edit, a webhook request and
  an export queued by `0.9.14-rc.1` were handled by the new workers. For the way back,
  a worker of `0.9.14-rc.1` received the waiting webhook request, the export and a
  repeated request; the six hours were shortened to 30 seconds for this. When the new
  worker was missing, the log named the queue.
- **Process limits.** The start script chose the defaults for 1, 2, 4 and 16 cores and
  refused wrong values. With the published `0.9.14` image and this script, 16 cores
  gave 4, 2 and 2 processes for `worker`, `mail-worker` and `import-worker`.
- **RabbitMQ on Compose**, with Podman Compose. Waiting tasks were still there after
  the container was removed or killed and created again. For tasks in the two new
  queues, only the removal was tried. A changed password, the way back to a broker
  without the fix and forward again, emptying the queues and restoring a copy behaved
  as the guide says.
- **Installer.** With Docker, an automated test installed `0.9.15`, replaced its
  installer and Compose file with the new ones and restored its backup. It kept the
  images of `0.9.15`, so it did not run the new workers. No tasks were waiting in that
  test.
- **Chart.** The rendered chart has the setting and the worker together or neither,
  and refuses wrong numbers of processes.

The figures in these notes come from the test of the release candidate, unless they say
otherwise. It ran on a shared machine, mostly once per row. They are measurements, not a
promise: yours depend on your data and hardware.

**On Kubernetes**, the chart and images of the release candidate passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile with the new
worker, checks the network rules, upgrades to the same chart with a changed value and
uninstalls it.

**Not tested:** Docker, except in the installer test above; Swarm; the all-in-one image;
a real Google Calendar; a host that really has 2 or 4 cores; and restoring a backup that
contains waiting tasks. On Kubernetes, the upgrade from `0.9.15`, the rollback to it and
slow webhooks were not tested. Two more things are open on Compose: late webhook
requests after going back to `0.9.15` and upgrading again, and a comparison of all
database tables before and after an upgrade during which nobody works.

Known problems, not new in this release:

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
- The worker log misses uncaught task errors, exceeded time limits and lost broker
  connections ([#776](https://github.com/szymczag/hangar/issues/776)). This also holds
  for `external-worker`: if an export or a project copy does not finish, its log may not
  say why. The webhook's own log shows failed webhook requests.
- If the mail server cannot be reached, or its name cannot be resolved, when Hangar sends
  a sign-in code, a password reset, an invitation or another account email, that email is
  not tried again ([#784](https://github.com/szymczag/hangar/issues/784)). With
  `EMAIL_DELIVERY_V2_ENABLED=1`, which the chart sets when `mail.enabled` is `true`, the
  same holds for unencrypted emails about work items. The code for this is the same in
  `0.9.15`. It matters more now, because waiting emails survive a restart and are sent
  right after the start: if you run the mail server beside Hangar, start it first. Request
  a new code or reset, or resend a workspace invitation. Withdraw a project invitation
  and invite the address again.
- A Google Calendar event of a workshop that could not be written 100 times is tried
  again every minute instead of every six hours. That takes about 22 days of failures,
  and an edit of the workshop starts over
  ([#777](https://github.com/szymczag/hangar/issues/777)).
- If somebody joins a project at the moment their account is deactivated, that project
  membership can stay active. It matters only if the account and the workspace
  membership are both restored later
  ([#774](https://github.com/szymczag/hangar/issues/774)).

Known behaviour in this release:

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
  as on `0.9.15`; the edit is stored.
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

**Rolling back to `0.9.15`** needs no schema change and no worker stop, and
`0.9.15` understands the tasks of this release. But it does not read the queues
`external` and `bulk`, so what still waits there depends on the installation:

- **Compose and Swarm with the bundled RabbitMQ.** `0.9.15` starts with an empty
  RabbitMQ and never sees the waiting tasks. Let them finish first, as note 1
  describes, but now both numbers have to be 0 for `celery`, `external`, `bulk`,
  `email` and `imports`. A lost export stays "queued" in the list, as note 1 says.
  Then run `HANGAR_RELEASE=v0.9.15 ./setup.sh upgrade` and `./setup.sh start`; on
  Swarm run `HANGAR_RELEASE=v0.9.15 ./swarm.sh upgrade`.
- **Kubernetes, the all-in-one image and your own RabbitMQ.** The queues need no step.
  RabbitMQ moves a waiting task to `worker` six hours after it was queued, so webhooks
  and exports can arrive that late. On Kubernetes run `helm upgrade` with
  `--version 0.9.15`. Name the `v0.9.15` all-in-one image, because the `stable` tag
  now points to `0.9.16`.

**If you go back on Compose and later upgrade again,** tasks that were still waiting
when you went back run then, however old they are: late history entries, notifications
and emails, and old webhook data after newer data. If you did not let the queues run
empty before going back, empty them after the second upgrade and before the start.
[The
guide](../../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
has the commands under "Going back to 0.9.15 or older and upgrading again".

The chart `0.9.15` refuses `mail.worker.concurrency`: remove it from your values file
first, and do not use `--reuse-values`, which carries it over. It ignores
`worker.concurrency` and `externalWorker`. The release check in this release's script
never refuses an older release.

A rollback changes no data in the database. It removes the three settings of note 4
from `plane.env`; if you changed them, set them again after the next upgrade. It
brings back one process per core, the slow tasks in `worker` with the delays above
and, on Compose, the loss of waiting tasks at every restart.

Rolling back further, to `0.9.14`, works as the [`0.9.15`
notes](hangar-v0.9.15.md#known-limitations-and-rollback) describe, with the queues
above. Rolling back to `0.9.16-rc.1`, `0.9.15-rc.1`, `0.9.14-rc.1`, `0.9.13-rc.1`,
`0.9.12-rc.1`, `0.9.11-rc.1`, `0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`,
`0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`,
`0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because
they are superseded.
