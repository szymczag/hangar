## Security and privacy

`0.9.4` is a security release. These notes cover everything it brings
compared with `0.9.3`.

**Deeply nested JSON is refused before it is parsed.** The API checks how
deeply any untrusted JSON is nested before it decodes it, and refuses it when
it is too deep. Before, deeply nested JSON could crash an API worker process.
Now:

- a request body nested deeper than 256 levels gets 400 with
  `"error_code": "json_too_deep"`, before any of it is parsed. The check reads
  exactly the text the decoder would read, in whatever encoding the body uses.
  This is the API's default JSON parser, so it covers every endpoint of the
  web app's API, the v1 API and the published boards;
- a JSON value sent in a form or multipart field over the same limit fails
  validation of that field with the message "Value is nested deeper than 256
  levels."; unlike a JSON body, the response carries no `error_code`. Every
  JSON field of every
  serializer is checked this way, including the fields generated for a model's
  JSON column;
- the same limit applies to the complex filter query parameter (400,
  `invalid_json`), the configuration of a Todoist import (400,
  `invalid_config`) and the responses of identity providers (OAuth providers,
  and an OIDC provider's discovery document, user info and signing keys),
  which are treated as malformed when too deep;
- the header and claims of an ID token from Google or an OIDC provider may be
  nested at most 32 levels; a deeper token is refused before the token library
  reads it and before the provider's signing keys are fetched. A security key's
  credential and its client data may be nested at most 32 levels, and each
  field of its response has a size limit, both checked before the WebAuthn
  library reads them;
- the API activity log, which records requests made with an API key, stores a
  body nested deeper than 32 levels only as a size marker, and the Content-Security-Policy report endpoint answers 400 to such a
  report and logs nothing of it.

A malformed JSON body still gets 400, but its message is now fixed text, such
as "JSON parse error - the body is not valid JSON"; the decoder's own message
is no longer returned.

The collaborative page editor follows the same limit. When the live server's
save of a page is refused as nested too deeply, the live server closes the
session, as it does for a page over the size limit, and editors then see a
banner, once the fallback save's one automatic attempt is refused, saying that the nesting limit is reached and live sync is off, and asking them
to reduce the nesting of lists, tables or callouts, then press Ctrl+S (Cmd+S
on macOS) to save or reload the page. A page with about sixty nested lists inside a callout in a
table still saves. `python manage.py resanitize_rich_text` now also lists
stored JSON values nested deeper than 256 levels, with a count per model and
field and the ids of the first ten, without decoding or changing them; see
[JSON nesting depth](../rich-text-sanitization.md#json-nesting-depth).

**A page the server stops syncing is no longer sent again in a loop.** When
the live connection is lost, the web app saves a page over HTTP instead. In
`0.9.3`, that fallback save re-sent the whole page about once a second while it
was refused after the live server closed the page as too large. It kept going
until the tab was closed, and the limit banner did not appear. It also ran on
pages the user cannot edit: when the live connection dropped, for example
while the live server restarted, the browser of a viewer or guest, or of
anyone on a locked or archived page, sent a burst of saves the API refused;
the `0.9.4-rc.1` stack test counted 131 refused saves from one guest's browser
before the test closed the page. The first release candidate, `0.9.4-rc.1`,
had these loops too, and after it closed a page as nested too deeply, it
re-sent the page many times a second; `0.9.4-rc.2` fixed them. Now:

- after the live server closes a page as too large (`document_too_large`) or
  nested too deeply (`document_too_deep`), the browser does not reconnect on
  focus or when it comes back online, and the fallback save makes at most one
  automatic attempt, which the API refuses, and then stops. That refusal,
  not the close itself, shows the limit banner, and Ctrl+S saves once the
  page is reduced. Any other close by
  the server, such as an administrator's or a restart, reconnects as before;
- the fallback save, Ctrl+S included, never runs on a page the user cannot
  edit: a viewer or guest, or a locked or archived page. If a page is locked
  or archived while a save is under way, the refusal stops the fallback save
  after that one request, without a banner, because the page already shows
  its state;
- the fallback save stops its automatic attempts when the API refuses the
  page itself, with any 4xx except 408, 425 and 429. A 401 shows a banner
  saying the session has ended; a 413 or a 400 `json_too_deep` shows the limit
  banner; any other refusal shows "Changes aren't being saved. Reload the page
  to keep working.";
- other failures (5xx, network errors, 408, 425 and 429) are retried after 2,
  4, 8, 16 and 32 seconds, then every 60 seconds. Failures are counted across
  repeated losses of the connection, so a connection that keeps dropping
  still raises the warning: from the fifth failure the "Changes aren't being
  saved" banner shows;
- the "Changes aren't being saved" and signed-out banners, and the failure
  count, clear when live sync returns, when a save succeeds, or when the
  editor moves to another page;
- Ctrl+S (Cmd+S on macOS) makes one save attempt after a stop or a limit
  close, so a page whose content was reduced can be saved. Once that save
  succeeds after a limit close, the limit banner clears and the autosave runs
  again every 30 seconds until the API refuses the page again. Live
  collaboration stays off until the page
  is reloaded; the known limitations below say what the editor sees.

The editor never discards its content: what an editor typed stays in the
browser while saving is stopped. The size limit banner now also ends with
"press Ctrl+S to save, or reload the page", in every language.

**Every rate limit takes a count from 1 to 999999.** Every rate setting of the
API (`API_KEY_RATE_LIMIT`, `ISSUE_EXPORT_RATE_LIMIT`, the sign-in, upload,
duplicate, import, calendar and runner rates, and the others) now takes a
count of at most six significant digits, after at most three leading zeros,
and a period word of at most 16 letters. Anything else stops the API, the
migrator, the workers and the scheduler at startup with an error that names
the setting. Before, a very large count all but switched the limit off, and
an extremely long one stopped startup with an error that did not name the
setting. The first upgrade note says what to check.

Stored error texts that name a database error no longer repeat its type: a
failed email notification's last error
(`EmailNotificationLog.last_error`) reads `IntegrityError (...)` instead of
`IntegrityError: IntegrityError (...)`, and other errors keep
`Type: message`. A link preview's stored fetch error renders its exception the
same way; that path cannot carry a database error, so it reads as before. The
test that checks how the API handles a caught database error now also checks
returned values, response arguments, stored values and the helpers a handler
passes the error to.

## Migrations and compatibility

Upgrade notes. Read these before you upgrade from `0.9.3`:

1. **Rate counts above 999999 stop startup.** If any rate variable in
   `plane.env`, in the all-in-one image's environment or in your Kubernetes
   values has a count above 999999, more than three leading zeros or a period
   word longer than 16 letters, the API, the migrator, the workers and the
   scheduler refuse to start after the upgrade, with an error that names the
   setting. Lower the count or shorten the period word (`10/minute`, `10/min`
   and `10/m` are the same) before you upgrade. On Kubernetes the chart's
   schema refuses such a value at `helm upgrade`, before anything changes.
2. **API behaviour changes.** Clients of the web app's API, the v1 API and
   the published boards see these changes:
   - a JSON body nested deeper than 256 levels gets 400 with
     `"error_code": "json_too_deep"`;
   - a JSON value in a form or multipart field nested deeper than 256 levels
     fails that field's validation (normally 400) with "Value is nested deeper
     than 256 levels.";
   - a filter or Todoist import configuration nested too deeply gets 400
     (`invalid_json` or `invalid_config`);
   - the message of a 400 for a malformed JSON body is fixed text and no longer
     quotes the decoder;
   - sign-in with an ID token whose header or claims are nested deeper than 32
     levels, or with a security-key response over its limits, is refused.
3. **Pages nested deeper than 256 levels can no longer be saved.** A page
   stored by an earlier release with a description nested deeper than that
   still opens, but the live server cannot save it until an editor reduces the
   nesting of its lists, tables or callouts. To find such pages before you
   upgrade or after, run `python manage.py resanitize_rich_text` in the `api`
   container; without `--apply` it only reports.
4. **Upgrade an installation on `0.9.4-rc.1` or `0.9.4-rc.2`.** Both are
   superseded by this release; `0.9.4-rc.1` has the save loop described above.
   Only the images and the version change; the values need no change. The
   chart, its values and the API are those of the candidates. The last
   paragraphs of this section give the steps, which run `update-script` first,
   because a candidate's script refuses a newer release.
5. **No new or changed background task.** This release adds no task and
   changes no task's arguments, so the workers need not be stopped before the
   API, and the queue need not be drained before a rollback to `0.9.3`.

**The Helm chart can set the unbound-image sweep and the export rate limit.**
The chart adds two values to the API ConfigMap, which the API, every worker,
the scheduler and the migrator read:

- `application.unboundImageSweep` sets `UNBOUND_IMAGE_SWEEP`: `"off"`,
  `dry-run` (the default) or `"on"`. Quote `"on"` and `"off"` in a values
  file, because YAML reads them unquoted as booleans, which the schema
  refuses;
- `application.issueExportRateLimit` sets `ISSUE_EXPORT_RATE_LIMIT`, by default
  `10/hour`.

The defaults are the API's own, so an upgrade with unchanged values keeps the
sweep in `dry-run` and the limit at 10 exports an hour. The chart schema now
caps the count of every rate value at 999999, `application.apiKeyRateLimit`
and the calendar rates included. Because the ConfigMap's checksum is a Pod
annotation, the upgrade restarts the API, Live, worker and scheduler Pods once,
and so does any later change to either value. The chart's other templates and
its Secrets are those of `0.9.3`. See
[Unbound-image sweep and work item export rate](../kubernetes/configuration.md#unbound-image-sweep-and-work-item-export-rate).

No migration. This release adds no database or license migration compared
with `0.9.3`, and the migrations lockfile is unchanged, so the upgrade needs no
downtime for the schema.

The Compose and Swarm deployment contract is that of `0.9.3`: the services,
`variables.env` and the installers' questions are unchanged, and the upgrade
adds nothing to `plane.env`. The Compose file changes as it does in every
release: its header names `v0.9.4`, and it pins the Hangar images to this
release's digests.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.3`:

- `api` carries the JSON nesting limit, the rate count cap and the stored
  error text changes (the Celery workers, the scheduler and the migrator run
  the `api` image);
- `web` shows the nesting limit banner when a page cannot be saved because
  it is nested too deeply, no longer re-sends a page the server stopped
  syncing or the API refused, and shows the new save banners, translated into
  every language. The in-app release notes name this release;
- `live` reports a save refused as nested too deeply to the page's editors and
  closes the session;
- the `space`, `admin` and `proxy` code is unchanged. `space`, `admin` and
  `live` are built with the shared editor and translation packages, whose
  changes they do not use;
- the all-in-one image bundles all of these.

Compared with `0.9.4-rc.2`, the chart and the application code are unchanged;
only the in-app release notes name this release. Compared with `0.9.4-rc.1`,
only the `web` code changes, with the shared editor package's collaboration
hook that it bundles and the page strings of every language; the chart and the
`api`, `live`, `space`, `admin` and `proxy` code are unchanged.

Before you upgrade, check every rate setting against the first upgrade note,
and check any integration that sends deeply nested JSON or relies on the text
of JSON parse errors against the second.

Upgrade from `0.9.3`. The installers pick `0.9.4` on their own as the latest
stable release, but the `0.9.3` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.4`, verifies it and changes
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
   `0.9.4`, the latest stable release.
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

Use the `v0.9.4` all-in-one image, which the `stable` tag now also points to, or
on Kubernetes run `helm upgrade` with `--version 0.9.4`; the values need no
change unless a rate in them breaks the first upgrade note, and the workers
need not be stopped first. Upgrading from a release older than `0.9.3`,
including `0.9.3-rc.1`, also brings what the [`0.9.3` notes](hangar-v0.9.3.md)
and the releases before it describe; read them first. In particular, an
upgrade from `0.8.0` or earlier stops the workers before the API, as the
[`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.4-rc.2`, nothing changes but the version: `0.9.4` is built from
the `0.9.4-rc.2` source with its own release notes, and no application code
changes since that candidate. If you run `0.9.4-rc.1`, the upgrade also brings
the `web` fix for the save loop. From either candidate, the chart, its values,
the deployment contract and the `api`, `live`, `space`, `admin` and `proxy`
code are those of `0.9.4`, and there is no migration. Upgrade by the stable
path above, because a candidate's script refuses `0.9.4` as a newer release:
on Compose and Swarm run `./setup.sh update-script` first, back up, run
`./setup.sh upgrade`, then on Compose `./setup.sh start`. The workers need not
be stopped first. Use the `v0.9.4` all-in-one image, or on Kubernetes run
`helm upgrade` with `--version 0.9.4`; only the images and the version change,
and the values need no change.

Product version is `v0.9.4`, Git tag `hangar-v0.9.4`, Helm chart version
`0.9.4`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.4`.

## Known limitations and rollback

`0.9.4-rc.1` and `0.9.4-rc.2` were the release candidates for this release
and are superseded by it; do not install them, and upgrade an installation on
either of them to `0.9.4`. An upgrade test of a populated installation from
`0.9.3` to `0.9.4-rc.1` passed, but in a browser its page editor showed no
limit banner and re-sent a page nested too deeply many times a second, as
described above; `0.9.4-rc.2` fixed that save loop, and the fallback save on
pages the user cannot edit, and changed nothing else. A populated upgrade from
`0.9.4-rc.1` to `0.9.4-rc.2` was tested, and the save loop is gone in every
scenario: a page nested too deeply and a 2.4 MB page each sent 1 refused save
in 120 seconds, the fallback save's one automatic attempt, a locked page sent 1 and stopped, a read-only guest sent none
while the live server restarted, and with the API down the retries backed off
after 2, 4, 8, 16 and 32 seconds and the warning showed from the fifth
failure.
The previous stable release, for upgrades and rollback, is `0.9.3`.
The release pipeline qualifies the Compose upgrade from `0.9.3` before it
publishes this release: `0.9.3` is installed from its release assets, filled
with data, backed up, upgraded with this release's script, and the backup is
restored into a fresh installation.

The known limitations of `0.9.3`, which its
[release notes](hangar-v0.9.3.md#known-limitations-and-rollback) list, still
apply, with this exception:

- the Helm chart now sets `UNBOUND_IMAGE_SWEEP` and `ISSUE_EXPORT_RATE_LIMIT`
  through `application.unboundImageSweep` and
  `application.issueExportRateLimit`, so on Kubernetes the sweep can be
  switched on and the export limit changed.

The all-in-one image is unchanged in this respect: its `plane.env` still does
not list `ISSUE_EXPORT_RATE_LIMIT`, and it still sets
`UNBOUND_IMAGE_SWEEP=dry-run` in its own `/app/plane.env`, which it exports
over the container environment, so `-e` cannot change the sweep; mount your
own `/app/plane.env` to set it.

In addition:

- A page nested deeper than 256 levels cannot be saved until its nesting is
  reduced, as the third upgrade note describes. The banner names lists, tables
  and callouts but not which part of the page is too deep.
- After the live server closes a page as too large or nested too deeply, live
  collaboration on that page stays off in that tab until it is reloaded, even
  once Ctrl+S has saved the reduced page; until then, other editors' changes
  do not appear and changes are saved over HTTP every 30 seconds. The limit
  banner appears only after the fallback save's one refused automatic
  attempt, not as soon as the server closes the page. After Ctrl+S has saved
  the reduced page, the limit banner clears, but the editor is not told that
  saving works again: the notice "Changes are being saved.
  Reload the page to resume live collaboration." does not appear, and the
  header keeps showing "Connection lost" while the page is in fact saved every
  30 seconds. Reloading the page resumes live collaboration. The cause is that
  the editor loses the mark of the server's close when the connection pauses
  after it, which is also why the fallback save makes its one refused
  automatic attempt after a limit close. Nothing loops and nothing is lost.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.3`** needs no schema change, no queue drain and no
worker stop: this release adds no background task and changes none. On
Compose, Swarm and the all-in-one image only the images change, and
`plane.env` needs no change; an all-in-one installation that follows the
`stable` tag has to name `v0.9.3` to roll back, because `stable` now points to
`0.9.4`. On Compose run
`HANGAR_RELEASE=v0.9.3 ./setup.sh upgrade` and then `./setup.sh start`; on
Swarm run `HANGAR_RELEASE=v0.9.3 ./swarm.sh upgrade`; use the `v0.9.3`
all-in-one image. On Kubernetes, if your values set
`application.unboundImageSweep` or `application.issueExportRateLimit`, remove
them first, because the `0.9.3` chart's schema refuses keys it does not know;
then run `helm upgrade` with `--version 0.9.3`. The ConfigMap then drops
both keys, so the API, Live, worker and scheduler Pods restart, and the sweep
runs in `dry-run` and exports are limited to 10 an hour per user again,
whatever you had set. The release check in this release's script never
refuses an older release, so it does not stand in the way of a rollback.
Everything created on this release stays readable there.

Rolling back brings back:

- JSON request bodies, form and multipart JSON values, filters, import
  configurations, provider responses, ID tokens and security-key responses
  decoded without a nesting limit, so deeply nested JSON can again crash an
  API worker process;
- JSON parse errors that quote the decoder's message;
- rate settings with any count, and a Helm chart that cannot set the sweep or
  the export rate;
- the doubled type name in a failed email notification's last error;
- page saves without a nesting limit, and no nesting limit banner;
- the fallback save that re-sends a page the live server closed as too large,
  about once a second, until the tab is closed, with no size limit banner,
  and that sends refused saves from the browser of a user who cannot edit the
  page whenever the live connection drops.

Rolling back to `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`,
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
