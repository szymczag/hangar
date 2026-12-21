## Security and privacy

`0.9.9` is a maintenance release that takes the fixes of the upstream Plane
1.5.3 release candidate (`1.5.3-rc1`) on top of the Plane 1.5.2 base. These
notes cover everything it brings compared with `0.9.8`: rich text in activity
entries and webhook payloads that is sanitized like stored text, activity and
notifications for work items added to a module through the v1 API, API
requests that are refused with 400 instead of failing, export links that
follow the storage settings, a phone sidebar that starts collapsed, and the
product name in every translation. This is its first release candidate.

**Activity and webhook values for rich text are sanitized.** Rich text reaches
the activity log and webhook payloads only in the form in which it is stored.
Now:

- the comment create and update routes of the v1 API and of the app hand the
  activity and webhook tasks the validated value of each field the request
  sent, with `comment_html` sanitized, never the raw request body. On the v1
  API, a comment sent as `comment_markdown` is rendered and sanitized first;
- a webhook's old and new values of `description_html` and `comment_html`
  pass through the same allowlist as stored rich text, for work items,
  projects, modules and comments. Other fields, and user and work item
  mentions, are unchanged.

This follows upstream Plane 2bf2857c7e. Stored comments and descriptions were
already sanitized, and nothing stored changes.

**Work items added to a module through the v1 API are recorded.** Adding work
items to a module through the v1 API now records one "added module" activity
per added work item, notifies its subscribers and subscribes the token's user
to it, as the app does. A work item that is already in the module gets none.
One request adds at most 1000 work items; a larger request gets 400 and adds
nothing. A comment edit sent as `comment_markdown` through the v1 API is now
recorded in the activity log as well.

**The phone sidebar starts collapsed.** On a phone, the app sidebar starts
collapsed and opens from the tab bar, and a tap outside the open sidebar
collapses it; a tap inside a menu or dialog opened from the sidebar does not.
At desktop width the sidebar keeps the state you chose. The work items header
on a phone shows the active layout's icon on its layout button, as the cycle,
module and view headers do.

**API fixes from the upstream 1.5.3 release candidate.** Now:

- a malformed pagination cursor, a page size of 0 or less, a negative page or
  a cursor past the offset limit (10^9 rows) gets 400 on the work item list,
  version and description version endpoints, where some failed with a server
  error; a cursor past the limit gets 400 on the other paginated lists too;
- moving work items to a cycle that is not in the project gets 400 "Target
  cycle not found" in the app and the v1 API, instead of a server error;
- a v1 module update accepts `sort_order` within ±10^9, as v1 cycles do, and
  refuses a value outside it with 400;
- a v1 project created with intake on gets its intake at once, so intake work
  items can be submitted, and the v1 projects-lite list ignores
  `order_by=sort_order` instead of failing;
- the profile statistics count of subscribed work items applies work item
  filters, and grouped lists of archived work items count each group;
- a saved filter keeps the intake status, and an older saved date range is
  converted with its dates in order;
- work item exports list only current assignees, once each; analytics ranges
  of the last 7, 30 and 90 days cover exactly that many days; module analytics
  exports name the modules; and a notification email shows each actor's first
  activity time;
- time zones with a negative half-hour offset show the right sign, and
  Guatemala, San Salvador, Managua, Belize and Panama are listed.

The export link and `MINIO_ENDPOINT_SSL` changes are described in the first two
upgrade notes.

**Hangar is named in every language.** Korean, Ukrainian, Turkish and Slovak
strings that spelled the former product name in their own script now say
Hangar, and Korean particles after it are corrected. German plurals and two
French messages are fixed. The branding check now rejects such respellings.

The web app also shows a label group's actions only to people who may edit the
project's labels, keeps fully transparent theme colours transparent, takes an
upload's type from its extension only when the extension is on the list of
supported types, so a name such as `file.constructor` is refused, and no longer
retries the project roles request after the server refused it. The first two
follow upstream Plane 42fa1a29ed and 2c3817dcf1.

No other security or privacy behaviour changes.

## Migrations and compatibility

**Upgrade notes.** Read these before you upgrade:

1. **`MINIO_ENDPOINT_SSL=1` now takes effect.** With the bundled object storage
   (`USE_MINIO=1`) and no `AWS_S3_PUBLIC_ENDPOINT_URL`, asset and export links
   use https even when `WEB_URL` is http. Set the flag to `0` or leave it unset
   to keep the `WEB_URL` scheme; the Compose and all-in-one defaults are `0`.
   Helm installs are unaffected, because the chart always sets a public
   endpoint.
2. **Export links are signed for `AWS_REGION`.** Without the bundled object
   storage (`USE_MINIO=0`), work item export download links are signed for
   `AWS_REGION` also when `AWS_S3_ENDPOINT_URL` is set; before, they were
   signed for boto3's default region there, which storage in another region
   refuses. On Kubernetes this applies with `pathStyle: false`, for
   `externalServices.objectStorage.region`. Check that the region is set to
   the bucket's region.
3. **Adding work items to a module through the v1 API notifies people.** Each
   added work item gets an activity entry, its subscribers are notified, and
   the token's user is subscribed to it. Integrations that add many work items
   at once should expect these notifications, and must send at most 1000 work
   items per request.
4. **More invalid API requests get 400.** A malformed cursor, a page size of 0
   or less, a negative page or a cursor past the offset limit, a move to a
   cycle that is not in the project, and a v1 module `sort_order` outside
   ±10^9 now get 400. Integrations that retried such requests after a server
   error should correct the request instead.
5. **The phone sidebar starts collapsed.** Screenshots or instructions for
   phone users that show the sidebar open may need an update.

After removal from a workspace, a member who reloads the page sees the
generic "Workspace not found" screen. This is by design: the screen does not
tell a person outside a workspace whether it exists.

The upstream base stays recorded as Plane 1.5.2, and the in-app build dialog
says "Built on Plane 1.5.2". The fixes taken from the 1.5.3 release candidate
are listed in the fork ledger.

No migration. This release adds no database or license migration compared
with `0.9.8`, and the migrations lockfile is unchanged, so the upgrade needs
no downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.8`.

No setting changes. The upgrade adds nothing to `plane.env`, and the Compose
and Swarm deployment contract is that of `0.9.8`: the services,
`variables.env` and the installers' questions are unchanged. The Compose file
changes as it does in every release: its header names `v0.9.9-rc.1`, and it
pins the Hangar images to this release's digests. The Helm chart's templates,
schema, values and Secrets are those of `0.9.8`; only its version, its image
digests and its README change, so the values need no change and the
ConfigMaps stay the same.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.8`:

- `api` carries the activity and webhook sanitizing, the v1 module and comment
  activity, the 400 answers, the export, analytics, notification email and
  time zone fixes, and the storage link settings (the Celery workers, the
  scheduler and the migrator run the `api` image);
- `web` carries the phone sidebar and layout icon, the label group, theme
  colour, upload name and roles request fixes, and the translations. The
  in-app release notes name this release;
- `space` and `admin` carry the translations and are rebuilt with the shared
  packages;
- `live` is rebuilt with the shared packages, whose changes act in the
  browser, and the `proxy` code is unchanged;
- the all-in-one image bundles all of these.

Upgrade from `0.9.8`, after reading the upgrade notes above. This is a
release candidate, so the installers do not pick it on their own, and the
`0.9.8` script refuses a newer release than its own. On Compose and Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.9-rc.1 ./setup.sh update-script`. It downloads and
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
3. Run `HANGAR_RELEASE=v0.9.9-rc.1 ./setup.sh upgrade`, as the owner of
   `plane-app/` or as root.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade removes the stack and deploys it again
   itself.
5. For later releases, run `HANGAR_RELEASE=<release> ./setup.sh update-script`
   (or plain `./setup.sh update-script` for the latest stable release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you
   what to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5.

Use the `v0.9.9-rc.1` all-in-one image, or on Kubernetes run `helm upgrade`
with `--version 0.9.9-rc.1`; the values need no change, and the workers need
not be stopped first. Upgrading from a release older than `0.9.8`, including
`0.9.8-rc.1`, also brings what the [`0.9.8` notes](hangar-v0.9.8.md) and the
releases before it describe; read them first. In particular, `0.9.8` refuses
GitHub, GitLab and Gitea sign-in through a provider that is not switched on in
God Mode, `0.9.7` signs each administrator out of God Mode once and its chart
checks `live.shutdownTimeoutSeconds` against the termination grace period, the
first proof of an account's email address that `0.9.6` introduced ends the
account's earlier sessions and personal API tokens, an upgrade from `0.9.3`
or earlier must check every rate setting against the first upgrade note of
`0.9.4`, and an upgrade from `0.8.0` or earlier stops the workers before the
API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe.

Product version is `v0.9.9-rc.1`, Git tag `hangar-v0.9.9-rc.1`, Helm chart
version `0.9.9-rc.1`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.9-rc.1`.

## Known limitations and rollback

This is the first release candidate for `0.9.9`. `0.9.8` stays the current
stable release, and the installers and the all-in-one `stable` tag keep
choosing it unless you name this release.

The known limitations of `0.9.8`, which its
[release notes](hangar-v0.9.8.md#known-limitations-and-rollback) list, still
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

**Rolling back to `0.9.8`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.8 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.8 ./swarm.sh
upgrade`; use the `v0.9.8` all-in-one image, which the `stable` tag still
points to; on Kubernetes run `helm upgrade` with `--version 0.9.8`. The
release check in this release's script never refuses an older release, so it
does not stand in the way of a rollback. Everything created on this release
stays readable there.

A rollback changes no data. Activity entries, notifications and subscriptions
that this release recorded stay in place.

Rolling back brings back:

- activity and webhook values built from the request body rather than the
  stored text, and no activity, notification or subscription for work items
  added to a module through the v1 API;
- server errors for the requests that this release refuses with 400;
- asset and export links that ignore `MINIO_ENDPOINT_SSL`, and export links
  that, without the bundled object storage, are signed for boto3's default
  region;
- the other `0.9.8` API behaviour: no activity entry for a v1
  `comment_markdown` edit, a v1 module `sort_order` outside ±10^9 that is
  accepted, a v1 project created with intake on but without its intake, and the
  earlier filter, export, analytics, notification email and time zone results;
- the `0.9.8` web app: the phone sidebar that starts open, the label group,
  theme colour, upload type and roles request behaviour of `0.9.8`, and the
  earlier translations.

Rolling back further, to `0.9.7`, works as the
[`0.9.8` notes](hangar-v0.9.8.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`,
`0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`,
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
