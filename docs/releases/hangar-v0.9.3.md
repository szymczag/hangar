## Security and privacy

`0.9.3` is a security release. These notes cover everything it brings
compared with `0.9.2`.

**Work item export files are private, and exports have their own rate limit.**
Every export file is now stored without an ACL, on every object store, and the
signed link the export records is the only way to read it: an unsigned request
for a new export file is refused with 403, unless the bucket's own policy
grants anonymous read, as the inherited `manage.py update_bucket` command can
set. No Hangar installer or chart sets one (see
[object storage served on the application origin](../rich-text-sanitization.md#object-storage-served-on-the-application-origin)).
`AWS_DEFAULT_ACL` is now unset (it was `public-read`), so no object Hangar stores is written with an ACL; every
read already went through a signed link. Starting an export
(`POST /api/workspaces/<slug>/export-issues/`) now:

- counts against its own per-user limit, `ISSUE_EXPORT_RATE_LIMIT`, by default
  `10/hour`. It is checked first, so a refused request spends nothing else;
- spends one unit of the per-user upload budget (`ASSET_UPLOAD_RATE_LIMIT`),
  because the export stores a file, like every other request that stores one.

Either limit answers 429 when it is spent. Reading the export history (`GET`)
is limited by neither. Export files written before this release keep the ACL
they were written with; the second upgrade note says what that means.

**Database errors are logged without the values of the rows they concern.**
The message and `DETAIL` of a database error quote the values of the row it
concerns; when a write to the user table fails, that can include the password
hash. Now:

- a database error (Django's or psycopg's, or an exception raised from one)
  that reaches logging as an exception is reduced by a filter to its type, the
  names of the constraint, table and column it concerns, and the stack frames;
  its message and `DETAIL` are not logged. The filter sits on every log
  handler of the API and the workers, including Celery's own handler and its
  task failure lines;
- where the API catches a database error, it puts the error into log text,
  the message of an exception it raises, or a stored field only by its type
  and the names of the constraint, table and column it concerns. The stored
  fields are a failed project copy's errors (`ProjectCopyJob.errors`, which
  the web app shows), a failed export's reason (`ExporterHistory.reason`) and
  a failed email notification's last error
  (`EmailNotificationLog.last_error`); other errors are stored as before. A
  test scans every exception handler that can catch a database error and
  checks its log calls, the arguments of the exceptions it raises, its
  attribute assignments and the keywords of its `create` and `update` calls;
  the three stored fields have their own tests (#590);
- the bundled PostgreSQL starts with `log_min_error_statement=panic` and
  `log_error_verbosity=terse`, so it logs a failed statement's error message,
  including the name of a violated constraint, but not the statement's text,
  the rejected row's values or the `DETAIL`, `HINT`, `QUERY` and `CONTEXT`
  lines. The message itself still quotes a value that does not parse as its
  column's type. This applies on Compose, Swarm, the build-from-source Compose file and
  the Helm chart's evaluation profile, and to existing databases once the
  upgrade restarts them. The third upgrade note covers an external database;
- sign-in and sign-out save only their own columns of the user row
  (`update_fields`), never the password column, so a failed sign-in write
  cannot carry the password hash in its statement. This covers sign-in to the
  app and the published boards, OAuth, OIDC and SAML included, security-key
  sign-in, God Mode sign-in and first-admin sign-up, and the sign-out of the
  app, the published boards and God Mode. The values recorded at sign-in are the same as before.

**Behaviour change: sub-work item counts include only the sub-work items the
caller can list.** `sub_issues_count` now counts exactly the sub-work items
the sub-work item list shows the caller: only sub-work items in the parent's
own project, and, for a caller who is an active guest of a project that does
not let guests view all work items, only those the guest created. This applies to
every response that carries the count, in the web app's API, the v1 API
(work items, cycles and modules) and epics. The published boards also count
only sub-work items in the parent's project. Before, the count could include
sub-work items of other projects and sub-work items a restricted guest cannot
list.

The web app's sign-in passes the email address to the forgotten-password page
in the page's navigation state, so the address no longer appears in the
address bar or the browser history. A link that carries `email` as a query
parameter still fills the form. The installers' log menu (`setup.sh` and
`swarm.sh`) and the new proxy question in `setup.sh` accept only digits; any
other non-empty answer is asked again and is never evaluated by the shell.

`storage_metadata` in API responses for files and attachments, in the web
app's API, the v1 API and the published boards, no longer carries the server's
bookkeeping keys `CopyTaskId`, `ValidationSource` and `RetiredBy`. Duplicating
a page now keeps an edit made to the original while its images are being
copied, keeps every image copy that edit embeds, and keeps the new page's
`created_by` and `updated_by`.

## Migrations and compatibility

Upgrade notes. Read these before you upgrade from `0.9.2`:

1. **API behaviour changes.** Clients of the web app's API and the v1 API see
   these changes:
   - `sub_issues_count` counts only the sub-work items the caller can list, as
     described above;
   - the date range filters `created_at__range` and `updated_at__range` take
     exactly two dates, as `"a,b"` or as a JSON list of two. One date, three
     or more, an empty value, an empty bound, a day that does not exist or a
     date-time with an offset gets 400 (`invalid_filterset`). Before, these
     got 500 or were ignored;
   - a filter ending in `__range` given as a list needs exactly 2 values,
     neither containing a comma, or the request gets 400;
   - a relative date filter (`N_weeks` or `N_months`) takes at most 4 digits
     (`\d{1,4}_(weeks|months)`) and a value of at most 1000. A larger value,
     or a literal date that does not parse, gets 400 instead of 500;
   - `storage_metadata` no longer carries `CopyTaskId`, `ValidationSource` or
     `RetiredBy`;
   - starting a work item export can get 429, as described above.
2. **Existing export files stay readable for up to about 9 days.** Export
   files written before this release with `USE_MINIO=1` (the bundled object
   storage on Compose and Swarm, and path-style object storage on Kubernetes)
   were stored `public-read`, and the upgrade does not change them: until they
   are deleted, they can be read without a signed link.
   The `delete_old_s3_link` job, which runs twice a day at 01:30 and 03:45 UTC,
   deletes an export file at its first run after it is 8 days old. So existing
   export files stay reachable for up to about 9 days after the upgrade.
   Exports written to other object storage (`USE_MINIO=0`) were already
   stored without an ACL. New exports are stored without an ACL everywhere,
   and an unsigned request for one gets 403. In both cases this holds unless
   the bucket's own policy grants anonymous read, as the inherited
   `manage.py update_bucket` command can set; no Hangar installer or chart
   sets one.
3. **The database logs failed statements without their text.** The bundled
   PostgreSQL on Compose and Swarm starts with the two settings above when the
   upgrade starts it again; on Kubernetes the evaluation profile's PostgreSQL
   restarts with them during `helm upgrade`. If you set
   `evaluation-postgresql.args` yourself, keep both options. An external or
   managed database, which the all-in-one image and the production profile
   always use, needs `log_min_error_statement = panic` and
   `log_error_verbosity = terse` in its own configuration: `postgresql.conf`,
   the managed service's parameters, or `ALTER SYSTEM SET` followed by
   `SELECT pg_reload_conf()`. To debug a database error, operators may lift
   `log_min_error_statement` and `log_error_verbosity` temporarily, then
   restore `panic` and `terse`.
4. **Library warnings now appear on the API console.** A logger that the
   logging configuration does not name and that is created after Django
   configures logging, such as botocore's, urllib3's or a Hangar module's own,
   now writes `WARNING` and above through the
   filtered console handler, as JSON lines like the API's own. Before, those
   records reached Python's last-resort handler, which wrote them unformatted
   and unfiltered. A database error is still logged by its type and object
   names only, as described above. Nothing is written twice: the named
   loggers do not pass their records on.
5. **New settings.** `ISSUE_EXPORT_RATE_LIMIT` (default `10/hour`) limits how
   many exports each user can start; `UNBOUND_IMAGE_SWEEP` (default `dry-run`)
   controls the sweep below. Both are optional. Compose and Swarm list them in
   `variables.env` and pass them to the containers, and the upgrade adds them
   to `plane.env` with their defaults. In the all-in-one image,
   `ISSUE_EXPORT_RATE_LIMIT` can be set with `-e`; `UNBOUND_IMAGE_SWEEP` is
   set to `dry-run` in the image's `/app/plane.env`, which the image exports
   over its environment at start, so `-e` does not change it: mount your own
   `/app/plane.env` to change it. The Helm chart sets
   neither, so a Kubernetes installation runs with both defaults.
6. **A new install asks how many proxies sit in front of Hangar.** On a new
   Compose install, `setup.sh` asks how many HTTP reverse proxies, load
   balancers or CDNs that append to `X-Forwarded-For` sit in front of Hangar,
   and writes that number plus one, for Hangar's own proxy, to `NUM_PROXIES`
   in `plane.env`. Enter answers 0, which writes `NUM_PROXIES=1`. Only a whole
   number from 0 to 9 is accepted. It then says how to check the value: after
   a sign-in from outside your network, `./setup.sh logs api` must show your
   own public address as `remote_addr`. With one or more proxies in front, it
   also says that `TRUSTED_PROXIES` must list only those proxies' address
   ranges and that Hangar's proxy must be reachable only through them. An
   upgrade or a repeated install never asks and never changes `NUM_PROXIES`.
   With `--yes` (`HANGAR_ASSUME_YES=1`), or with no answer on standard input,
   it does not ask, leaves `NUM_PROXIES` empty and prints a notice to set it.
   `swarm.sh` does not ask.
7. **One new background task, which needs no worker stop.** This release adds
   the scheduled task `delete_unbound_images`, which the scheduler starts once
   a day and which takes no arguments. No other task is added, and no task's
   arguments change, so the workers need not be stopped before the API. A
   `0.9.2` worker that receives the new task during the upgrade discards it;
   the message carries no personal data.

**A daily sweep of unused description images only logs until it is switched
on.** Every day at 04:30 UTC the sweep looks at description images that
were uploaded more than 30 days ago and are bound to no work item, draft,
comment or page: typically an image pasted into a create dialog for a work
item, intake item or draft that was then closed without saving, or a
published board's comment image whose comment was never saved. An image is kept while any stored text of its
workspace embeds it, including description history, archived and deleted
records that can still be recovered, and the stored state of collaborative
documents. `UNBOUND_IMAGE_SWEEP` decides what the sweep does with the others:

- `off`: nothing;
- `dry-run`, the default: it deletes nothing and logs each image it would
  delete (`assets:unbound-sweep-candidate`, with its id, object key, workspace
  and age);
- `on`: it deletes the record and the stored file, and logs each one
  (`assets:unbound-swept`).

Any other value stops the API, the workers and the scheduler from starting. Each run handles at most 2,000
images and also logs a summary (`assets:unbound-sweep`). Review the dry-run
lines before you set `on`. [Secure file uploads](../secure-file-uploads.md)
describes the sweep's rules and bounds.

No migration. This release adds no database or license migration compared
with `0.9.2`, and the migrations lockfile is unchanged, so the upgrade needs no
downtime for the schema.

The Helm chart changes in one value: `evaluation-postgresql.args` in
`values.yaml` starts the evaluation profile's PostgreSQL with
`-c log_min_error_statement=panic -c log_error_verbosity=terse`. Its templates,
schema and Secrets are those of `0.9.2`, and the production profile, which
deploys no PostgreSQL, renders as before. The chart still sets neither
`UNBOUND_IMAGE_SWEEP` nor `ISSUE_EXPORT_RATE_LIMIT`.

The Compose and Swarm deployment contract changes, but needs no action: the
services are those of `0.9.2`; `variables.env` and the Compose file's shared
API settings gain the optional `ISSUE_EXPORT_RATE_LIMIT` and
`UNBOUND_IMAGE_SWEEP`, each with its default; and the bundled `plane-db`
service starts with the two PostgreSQL logging options. `setup.sh` asks the
proxy question on a new install, and the log menus of `setup.sh` and
`swarm.sh` accept only digits. Apart from that, the Compose file changes as it
does in every release: its header names `v0.9.3`, and it pins the Hangar
images to this release's digests.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.2`:

- `api` carries the export, logging, sign-in, sub-work item count, date filter,
  page duplicate and `storage_metadata` changes, the error texts of failed
  project copies, exports and email notifications that name only the error's
  type and the constraint, table and column it concerns, and the unbound-image
  sweep
  (the Celery workers, the scheduler and the migrator run the `api` image);
- `web` removes an image whose upload fails from the editor and shows an
  "Image not uploaded" error message, translated into every language. The
  removal is kept out of the undo history, so undo does not bring back an
  empty placeholder. Its sign-in shows "Forgot your password?" only when the
  instance can send email, and passes the email address to the
  forgotten-password page outside the address. A failed action whose progress
  is shown as a message no longer also raises an unhandled error in the
  browser. The in-app release notes name this release;
- `space` shows the same message when an image upload fails in its editor, and
  has the same message fix;
- `admin` has the same message fix;
- the `live` and `proxy` code is unchanged. `live` is built with the shared
  editor package, whose only change is on the browser's image upload path;
- the all-in-one image bundles all of these.

Before, the web app's sign-in showed "Forgot your password?" without email
delivery and then only a banner saying no reset link could be sent; that
banner and its message are gone.

Before you upgrade, check any integration that sends date range filters,
reads `sub_issues_count` or downloads export files against the first two
upgrade notes, and, if your database is external, set the two PostgreSQL
logging settings.

Upgrade from `0.9.2`. The installers pick `0.9.3` on their own as the latest
stable release, but the `0.9.2` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.3`, verifies it and changes
   nothing if a check fails. It checks the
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
3. Run `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks
   `0.9.3`, the latest stable release.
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

Use the `v0.9.3` all-in-one image, which the `stable` tag now also points to, or
on Kubernetes run `helm upgrade` with `--version 0.9.3`; the values need no
change and the workers need not be stopped first. Upgrading from a release older
than `0.9.2`, including `0.9.2-rc.1`, also brings what the
[`0.9.2` notes](hangar-v0.9.2.md) and the releases before it describe; read them
first. In particular, an upgrade from `0.8.0` or earlier stops the workers
before the API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.3-rc.1`, nothing changes but the version: `0.9.3` is built from
the `0.9.3-rc.1` source with its own release notes, and no application code
changes since the candidate. The chart, the deployment contract and the images'
code are those of `0.9.3-rc.1`, and there is no migration. Upgrade by the stable
path above, because the candidate's script refuses `0.9.3` as a newer release:
on Compose and Swarm run `./setup.sh update-script`, back up, run
`./setup.sh upgrade`, then on Compose `./setup.sh start`. The workers need not
be stopped first. Use the `v0.9.3` all-in-one image, or on Kubernetes run
`helm upgrade` with `--version 0.9.3`; the values need no change.

Product version is `v0.9.3`, Git tag `hangar-v0.9.3`, Helm chart version
`0.9.3`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.3`.

## Known limitations and rollback

`0.9.3-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.3`. An
upgrade test of a populated installation from `0.9.2` to `0.9.3-rc.1` passed.
The previous stable release, for upgrades and rollback, is `0.9.2`.
The release pipeline qualifies the Compose upgrade from `0.9.2` before it
publishes this release: `0.9.2` is installed from its release assets, filled
with data, backed up, upgraded with this release's script, and the backup is
restored into a fresh installation.

The known limitations of `0.9.2`, which its
[release notes](hangar-v0.9.2.md#known-limitations-and-rollback) list, still
apply, with these exceptions:

- `sub_issues_count` no longer counts sub-work items a restricted guest
  cannot list, which the `0.9.1` notes listed;
- the web app's sign-in no longer shows "Forgot your password?" without email
  delivery, and the editor now says when an image upload fails, which the
  `0.9.0` notes listed. A refused copy of an existing image still shows
  "Error loading image";
- an image pasted into a create dialog that is closed without saving is now
  removed by the unbound-image sweep after 30 days, once
  `UNBOUND_IMAGE_SWEEP` is `on`, which the `0.9.0` notes listed as not swept.

In addition:

- When the API serves a streaming response whose content is a synchronous
  iterator, such as a page's stored description or a static file, Django
  issues a Python warning, once per API worker process: "StreamingHttpResponse
  must consume synchronous iterators in order to serve them asynchronously.
  Use an asynchronous iterator instead.", attributed to its own
  `django/core/handlers/asgi.py`. Hangar does not route Python warnings into
  logging, so this warning reaches the API console as plain text, not as JSON
  through the filtered handler. It carries only that fixed message and its
  source location in Django, no request or user data.
- The Helm chart cannot set `UNBOUND_IMAGE_SWEEP` or
  `ISSUE_EXPORT_RATE_LIMIT`, so on Kubernetes the sweep only logs and exports
  are limited to 10 an hour per user.
- The all-in-one image's `plane.env` does not list `ISSUE_EXPORT_RATE_LIMIT`;
  set it with `-e` or a line in `/app/plane.env`.
- The all-in-one image sets `UNBOUND_IMAGE_SWEEP=dry-run` in its own
  `/app/plane.env`, which it exports over the container environment, so `-e`
  cannot change the sweep; mount your own `/app/plane.env` to set it.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.2`** needs no schema change. Only the images change on
Compose, Swarm and the all-in-one image; an all-in-one installation that
follows the `stable` tag has to name `v0.9.2` to roll back, because `stable`
now points to `0.9.3`. On Kubernetes the chart also drops
`evaluation-postgresql.args`, and the evaluation PostgreSQL restarts without
it. The workers need not be stopped and the queue need not be drained first:
a `0.9.2` worker discards a queued `delete_unbound_images` message, which
carries no personal data. The scheduler keeps its schedule in the database and
never removes an entry, so after the rollback the `0.9.2` scheduler still
sends `delete_unbound_images` every day at 04:30 UTC, and a `0.9.2` worker
discards it and logs that it did. This is harmless, and it stops after the
next upgrade. Everything created on this release stays readable
there. On Compose run `HANGAR_RELEASE=v0.9.2 ./setup.sh upgrade` and then
`./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.2 ./swarm.sh upgrade`;
use the `v0.9.2` all-in-one image, or on Kubernetes run `helm upgrade` with
`--version 0.9.2`. The release check in this release's script never refuses an
older release, so it does not stand in the way of a rollback. On Compose and
Swarm the rollback's `plane.env` comes from the `0.9.2` template, which has no
`ISSUE_EXPORT_RATE_LIMIT` or `UNBOUND_IMAGE_SWEEP`; `0.9.2` reads neither.

Rolling back brings back:

- new export files written `public-read` with `USE_MINIO=1`,
  `AWS_DEFAULT_ACL` set to `public-read`, and exports with no limit of their
  own that spend no upload budget;
- database error messages and `DETAIL` lines, with the row values they quote,
  in the API and worker logs and in the stored error texts of failed project
  copies, exports and email notifications, and unnamed loggers writing through Python's
  unfiltered last-resort handler;
- the PostgreSQL defaults for `log_min_error_statement` and
  `log_error_verbosity` on the bundled database of Compose and Swarm and on the
  evaluation profile's PostgreSQL, so a failed statement is logged with its
  text and the rejected row's values;
- sign-in and sign-out saves that write every column of the user row;
- `sub_issues_count` that counts sub-work items of other projects and
  sub-work items a restricted guest cannot list;
- malformed date range and relative date filters that get 500 or are
  ignored;
- the bookkeeping keys in `storage_metadata`, and page duplicates that can
  lose an edit made during the copy and clear `created_by` and `updated_by`;
- an editor that keeps a broken preview when an image upload fails, and the
  "Forgot your password?" banner without email delivery;
- no unbound-image sweep. Images the sweep deleted with `on` stay deleted;
- the forgotten-password page receiving the email address in its address.

The installers you already have keep the proxy question and the digit-only
log menu until you replace them with `update-script`. Rolling back to
`0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not
supported, because they are superseded.
