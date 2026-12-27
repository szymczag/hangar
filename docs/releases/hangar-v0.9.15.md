## Security and privacy

`0.9.15` notifies people who are mentioned, lets people join a project from the
invitation email, counts filtered work items once and gives page loads their own
rate limit. These notes cover everything it brings compared with `0.9.14`. It has
the code of its release candidate, `0.9.15-rc.1`.

Project invitations have new rules about who may invite whom, how long an
invitation is valid and which role it gives. Note 2 lists them.

## Migrations and compatibility

**More mentions notify people.** Several mentions were stored without telling
anybody, or were lost. These now send one notification, and one email if the
person has emails about mentions switched on:

- a mention in the description of a new work item, sub-item or epic, of an intake
  item created in the app, and of a draft when it becomes a work item. Before,
  nobody was told, or the person got one notification for each assignee, about
  the assignment;
- a mention added while somebody keeps editing the same description. Before, it
  was lost when that person's previous change to the item was also an edit of the
  description.

An edit that does not touch the description no longer drops the item from the
"mentions" filter. See note 1 for who gets messages they did not get before.

**Project invitations work from the email.** The link opens a page where the
invited person accepts or ignores the invitation, also when they are signed out or
have no account yet. After accepting, the page opens the project. This concerns
project invitations created through the internal API (`/api/`). In the web app, the
"Add members" dialog of a project adds workspace members directly, as before. See
note 2.

**Work items that match several filter values are counted once.** With a filter
on several labels, assignees, modules, cycles, mentions or subscribers, an item
that matched two of them came back twice. Now it is listed and counted once on
boards, Gantt charts, spreadsheets, and cycle, archived, workspace and profile
lists. Totals can therefore be lower than before; see note 3.

**Page loads have their own rate limit.** More than 30 page loads a minute from
one address ended in "Hangar didn't start correctly". Page loads now have a
separate limit of 300 requests a minute per address (`INSTANCE_RATE_LIMIT`). Over
it, the web app says "Too many requests right now" and opens by itself, usually
within a minute. See note 4.

**Edits of long descriptions put less load on the server.** An edit sent the
whole previous description to the background tasks several times, even when only
the priority changed. In a test of this change alone, with a 100 KB description and
no webhook, a priority change sent 5 KB to RabbitMQ instead of 418 KB, and the
worker used 17 instead of 29 ms of CPU time. With a webhook it was 213 KB instead
of 626 KB. In the test of the release candidate, with a webhook, the worker used 72
to 80 instead of 104 to 113 ms. An edit of the description itself gains little.

Choosing "No estimate" now leaves an entry in the history and notifies
subscribers. Before, the entry was missing, together with every other change in the
same request. Time estimates also appear in the history.

The "subscribed" notification filter no longer shows work items you are assigned
to. They are under "assigned", and return to "subscribed" if you are unassigned
and still subscribed.

Read these notes before you upgrade from `0.9.14`:

1. **Some people get more notifications and emails.**
   - "Make a copy" of a work item creates a new one, so everybody mentioned in
     the copied text is notified.
   - Work items created through the public API (`/api/v1/`) with
     `description_html` notify the people they mention. Check scripts that create
     many items with mentions. Markdown descriptions create no mentions.
   - Work items that arrive through the published intake form or the public intake
     API, imports and copies of a whole project still notify nobody about
     mentions.
   - The author, people outside the project and guests who may not see the item
     get nothing. Somebody who is assigned and mentioned in one request gets only
     the message about the mention.
   - Mentions that were lost before the upgrade do not come back by themselves,
     and nobody is notified about them later. Remove the mention and add it again.
2. **Project invitations sent before the upgrade have to be sent again.** Their
   links do not work. These rules apply now:
   - **Who may invite.** A project admin may invite active members of the
     workspace. Inviting anybody else also takes the right to invite to the
     workspace: a workspace admin has it, and a member if the instance lets members
     invite. If one address in a request may not be invited, nobody is invited.
   - **How long it is valid.** Seven days from its creation. There is no resend: to
     renew an invitation, withdraw it and invite the address again. An invitation
     also cannot be accepted while its sender no longer has the right to send it.
   - **Which role it gives.** The workspace role on the day of accepting counts:
     workspace guests and admins get that role in the project, workspace members
     the role in the invitation. Somebody who is already in the project keeps their
     role.
   - **When it is withdrawn.** When the person leaves the project or the workspace
     or is removed from it, and when they change the email address of their account
     or deactivate it.
   - **With sign-up switched off** (`ENABLE_SIGNUP=0`), invite a person without an
     account to the workspace first.
   - **API clients.** The invitation responses contain only the fields that the
     pages use, so check which ones your client reads; `expires_at` is new.
     Inviting an active member of the project, or the same address twice in one
     request, answers 400, and an address the sender may not invite 403.
   - **A reserved address.** `project-invitations` can no longer be chosen as the
     address of a workspace. If a workspace already has it, that address now opens
     the invitation page instead of the workspace's home page, also after signing
     in. The workspace's data and its other pages stay as they are.

   See [project invitations](../authorization-model.md#project-invitations).

3. **Filtered lists can look different.** The items found are the same.
   - Totals drop where an item was counted several times.
   - A list filtered and sorted by the same relation, for example by label, can
     have another order: it now sorts by the item's first label, as an unfiltered
     list does, not only by the labels in the filter.
   - Lists with such a filter can take longer, because each item is counted once.
     In the test of the release candidate, in a project of 10,000 work items, the
     list filtered by two labels took about 125 instead of about 100 ms, and the
     board about 450 instead of about 380 ms, in repeated runs. The Gantt chart with
     that filter, and the list and the board without one, stayed level or got
     slightly faster.
   - In an earlier test of this change alone, also with 10,000 work items, Gantt
     charts took 18 to 65 ms longer. Lists and boards mostly stayed level or got
     faster there; the largest increase was 100 ms, in a workspace list.
   - In the internal API (`/api/`), a JSON array in a filter now means all its
     values; before, only the last one counted. Where a filter takes one value, an
     array of several now answers 400, for example for `label_id`, `priority` and
     dates; for `state_group` and `is_draft` it finds nothing.
4. **Check `ANON_RATE_LIMIT` before you upgrade.** It limits the other API
   requests without a session, 30 a minute per address by default. Compose and
   Swarm did not pass it to the API before. If your `plane.env` contains it, the
   value applies from now on, and a malformed one, such as `30` or `0/minute`,
   stops the API and the workers at startup; their log names the variable. An empty
   value means the default. The same rules hold for `INSTANCE_RATE_LIMIT`, which
   covers signed-in people too.
   - On Compose and Swarm, change either one in `plane.env`, then run
     `./setup.sh restart` or `./swarm.sh redeploy`; see note 6 first. The
     all-in-one image takes both with `-e`. In the chart they are
     `application.anonRateLimit` and `application.instanceRateLimit`.
   - People behind one address share both limits. If the message about too many
     requests appears in normal use, check `NUM_PROXIES` first, then raise
     `INSTANCE_RATE_LIMIT`.
5. **A webhook gets only edits made while it is on.** One that is switched on right
   after an edit no longer receives that edit. Before, it sometimes did.
6. **On Compose, let the background tasks finish before you upgrade.** The
   `upgrade`, `stop` and `restart` commands of `setup.sh` remove the containers, and
   tasks still waiting in the bundled RabbitMQ are then lost. History entries,
   notifications, emails or webhook requests can be missing; the edits themselves
   are saved. A rollback loses them too. This is older than this release, which does
   not fix it ([#778](https://github.com/szymczag/hangar/issues/778)).
   - Before each of these commands, at a quiet time, wait for running exports to
     finish: the numbers below do not count them. Then run this in the folder that
     contains `plane-app/`, as its owner or as root, with `docker-compose` where only
     that is installed:

     ```bash
     docker compose -f plane-app/docker-compose.yaml --env-file plane-app/plane.env \
       exec plane-mq rabbitmqctl -q list_queues -p plane \
       name messages_ready messages_unacknowledged
     ```

     Go on when both numbers are 0 for `celery`, `email` and `imports`, and ignore
     the other queues. If you changed `RABBITMQ_VHOST`, use it in place of `plane`.
     The second number counts running imports and tasks that wait for a set time.

   - This can take a while. The cleanup after an upload waits 11 minutes, and for
     some images from old releases about an hour. A webhook request that its receiver
     does not answer is tried again up to five times, up to ten minutes apart, and
     new edits add more. If you do not wait, those requests are never sent.
   - Swarm uses the same Compose file but was not tested for this, so take the same
     care there. Your own RabbitMQ (`AMQP_URL`) is not removed by these commands.
   - The notes of `0.9.15-rc.1` and of earlier releases say that the queue need not
     be drained. For Compose, that was wrong.

No migration. This release adds no database, `ext` or license migration
compared with `0.9.14`. It adds no background task and changes no task's
arguments. Some task messages are smaller, and the workers of `0.9.14` and of
this release understand each other's messages. So the workers need not be stopped
before the API, and neither the upgrade nor a rollback to `0.9.14` needs an empty
queue for the sake of compatibility. On Compose, waiting tasks are lost for another
reason; see note 6. While old workers still run, they handle mentions the old way.

On Kubernetes, a project invitation created while `helm upgrade` runs can still get
a link that does not work: create it after the upgrade.

Two new settings: on Compose and Swarm the upgrade adds
`ANON_RATE_LIMIT=30/minute`, unless you set it, and
`INSTANCE_RATE_LIMIT=300/minute` to `plane.env`. The chart gains the two values
named in note 4. The other values, the Secrets and the installers' questions are
those of `0.9.14`. The new texts, for the invitation page and for too many
requests, are translated into all languages; native speakers have not reviewed the
translations.

Each release builds all seven Hangar images afresh with refreshed Alpine
packages, so every image digest changes. Of the application code, `api` and `web`
change, and `admin` refuses the reserved workspace address of note 2. `web`,
`admin`, `space` and `live` are built with axios 1.22.0 instead of 1.21.0. The
`proxy` code does not change. The all-in-one image bundles all of them.

Upgrade from `0.9.14` or `0.9.15-rc.1`. The upgrade runs no migration. The
installers pick `0.9.15` on their own as the latest stable release, but the
`0.9.14` script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.15`, verifies it and changes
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
3. Let the background tasks finish, as note 6 describes. Then run
   `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks `0.9.15`,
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

Use the `v0.9.15` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.15`; the values need no
change.

From `0.9.15-rc.1`, take the same steps. Only the release notes and the in-app
release notes change, so notes 1 to 5 already apply to you: on Compose and Swarm
both settings are in `plane.env`, and project invitations sent from the candidate
keep working.

Upgrading from a release older than `0.9.14`, including `0.9.14-rc.1`, also
brings what the [`0.9.14` notes](hangar-v0.9.14.md) and the releases before it
describe; read them first. From `0.9.12` or older, an external PostgreSQL needs
the `ALTER ROLE` command that the [`0.9.13` notes](hangar-v0.9.13.md) describe.

Product version is `v0.9.15`, Git tag `hangar-v0.9.15`, Helm chart version
`0.9.15`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.15`.

## Known limitations and rollback

**Tested on the release candidate.** The published `0.9.15-rc.1`, which has this
release's code, passed a test on one Docker Compose installation with one API
process and synthetic data. The test started from `0.9.14-rc.1`, which has the code
of `0.9.14`; the rollbacks went to `0.9.14` itself, and two more upgrades started
from there.

- **Upgrade and rollback.** The checksums of the release assets matched, Cosign
  verified the signature, and the containers ran the published images. With
  `setup.sh`, three upgrades and two rollbacks worked without a migration; the four
  that were timed took 64 to 87 s until Hangar was ready. In the first upgrade,
  the content of all 163 database tables stayed the same, apart from bookkeeping
  tables. `plane.env` changed only in `APP_RELEASE` and the two limits, and a value
  of `ANON_RATE_LIMIT` that was already there was kept and applied. Data created on
  the candidate could be read and edited after the rollback.
- **Project invitations.** The link page, accepting and ignoring, on wide and
  narrow screens, with new, existing and guest accounts, worked as described. So did
  the rules in note 2 about who may invite, expiry, a sender who lost the right, and
  withdrawal after leaving, removal or deactivation. Not tried on this installation:
  changing the email address of an account, `ENABLE_SIGNUP=0`, and a workspace role
  that differs from the invited one. Project invitations sent before the upgrade had
  to be withdrawn and sent again.
- **Mentions, estimates and webhooks.** Each person mentioned got one notification
  and one email. The author, people outside the project and guests without access
  got none, and neither did anybody for Markdown descriptions and the public intake
  API. Not tried: the published intake form, imports and copies of a whole project.
  "No estimate" appeared in the history. For 18 kinds of action, webhooks got the
  same number of requests, with the same events and fields, as before.
- **Filters.** With two labels, assignees, modules, cycles, mentions or subscribers,
  no item was repeated on the lists, boards, Gantt charts and spreadsheets, and the
  totals matched.
- **Page loads.** 70 page loads by one signed-in person were not refused. Over the
  limit, the web app showed the message and opened by itself after about a minute.
- **Regression scripts.** 163 checks passed and 5 failed: the same counts, in the
  same scripts, as in the previous test, on `0.9.14-rc.1`. The database indexes
  were intact.
- **Worker log.** It showed one error, in a notification; the code at that place is
  the same in `0.9.14`.

**Tested before the release candidate.** Each change was tested on its own, with
automated tests in a development environment and synthetic data:

- **Filters.** Old and new code returned the same work items in thousands of
  generated filters and requests, without repeats in the new code.
- **Background tasks.** For the smaller task messages, old and new code ran the
  same edits, in order and with the tasks shuffled, and side by side as during an
  upgrade. No notification, email or webhook request of the old code was missing.
  The changes to mentions and estimates came later and have their own tests.
- **Project invitations.** In a browser, from the link in the email text, with new
  and existing accounts and starting signed out, on an earlier state of the change.
  No real email was sent, and sign-in through an identity provider was not tried.
- **Page loads.** Through the bundled proxy, on an empty instance, the 151st load
  of the sign-in page within a minute was the first one refused; before, it was
  the 16th. A load of that page counts as two requests.

The figures in these notes come from these tests of the single changes, unless they
name the test of the release candidate. Both ran on shared machines. They are
measurements, not a promise: yours depend on your data and hardware.

**On Kubernetes**, the chart and images of the release candidate passed the Helm
end-to-end test on Kubernetes 1.36. It installs the evaluation profile, checks the
network rules, upgrades to the same chart with a changed value and uninstalls it.

**Not tested:** Swarm, the all-in-one image, HTTPS, an external PostgreSQL, a real
mail server, sign-in through Google, OIDC or SAML (also from an invitation link),
and restoring a backup. The test of the release candidate also left out two API
processes, 80 clients at once, a database restart under load, inviting while
RabbitMQ is down and `EMAIL_DELIVERY_V2_ENABLED=1`. On Kubernetes, the upgrade
from `0.9.14`, the rollback to it and the changes themselves were not tested.

Known problems, not new in this release except where it says so:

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
  Somebody assigned and mentioned in one request is told only about the mention;
  this is new in this release for new work items, and was already so for edits
  ([#772](https://github.com/szymczag/hangar/issues/772)).
- The worker log misses uncaught task errors, exceeded time limits and lost broker
  connections ([#776](https://github.com/szymczag/hangar/issues/776)).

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
  as on `0.9.14`; the edit is stored.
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

**Rolling back to `0.9.14`** needs no schema change and no worker stop, and
`0.9.14` understands the tasks that this release queued. On Compose, those tasks
are lost if they still wait, so let them finish first, as note 6 describes. Then
run `HANGAR_RELEASE=v0.9.14 ./setup.sh upgrade` and `./setup.sh start`; on Swarm
run `HANGAR_RELEASE=v0.9.14 ./swarm.sh upgrade`; name the `v0.9.14` all-in-one
image, because the `stable` tag now points to `0.9.15`; on Kubernetes run
`helm upgrade` with `--version 0.9.14`. The chart `0.9.14` refuses
`application.anonRateLimit` and `application.instanceRateLimit`: remove them from
your values file first, and do not use `--reuse-values`, which carries them over.
The release check in this release's script never refuses an older release.

A rollback changes no data. It removes `ANON_RATE_LIMIT` and
`INSTANCE_RATE_LIMIT` from `plane.env`; if you changed them, set them again after
the next upgrade. Links in project invitation emails stop working until the next
upgrade. The rollback brings back the lost mentions, the repeated work items in
filtered lists, the limit of 30 page loads a minute and the earlier rules for
project invitations.

Rolling back further, to `0.9.13`, works as the [`0.9.14`
notes](hangar-v0.9.14.md#known-limitations-and-rollback) describe. Rolling back to
`0.9.15-rc.1`, `0.9.14-rc.1`, `0.9.13-rc.1`, `0.9.12-rc.1`, `0.9.11-rc.1`,
`0.9.10-rc.1`, `0.9.9-rc.1`, `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`,
`0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`,
`0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because
they are superseded.
