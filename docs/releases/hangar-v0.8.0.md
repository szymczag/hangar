## Security and privacy

**Spaces sends the web app's security headers, and other sites may frame only
its boards.** Up to and including `0.7.0`, the
Spaces start page (`/spaces/`) went out without `X-Content-Type-Options` or
`Referrer-Policy`, and board pages sent a different set from the web app and
God Mode: `Referrer-Policy: origin-when-cross-origin`, HSTS with `preload`,
`X-DNS-Prefetch-Control: on` and no `X-Frame-Options`. Every page the space
server renders and every data request now sends the same baseline as the web
app:

- `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin`, `X-XSS-Protection: 0`
  and `Strict-Transport-Security: max-age=31536000; includeSubDomains`,
  without `preload`. `X-DNS-Prefetch-Control` is no longer sent.
- `X-Frame-Options` follows the page's class. It is `DENY` on those responses
  when the embedding list is `'none'`. Otherwise it is `SAMEORIGIN`, except on
  a board page whose enforced policy names other origins: there only
  `frame-ancestors` can express the list, so `X-Frame-Options` is left out.
- The Content-Security-Policy's `frame-ancestors` carries the embedding list
  only on board pages. The sign-in page, the not-found and error pages, and a
  board that ends in an error, send `frame-ancestors 'self'` (`'none'` when the
  list is `'none'`), so another site can frame a board but not the sign-in
  page.
- The sign-in view shows no email, password or code field when it is
  displayed inside a frame, only a button that opens sign-in in a new tab. The
  other sign-in
  actions on a framed board open a new tab the same way, with no opener and no
  referrer, or are disabled or hidden.
- Files the space server serves from its build (`/spaces/assets/*`, the
  favicons and the web manifest) now send `X-Content-Type-Options: nosniff`
  and `Referrer-Policy: strict-origin-when-cross-origin`. Their cache headers
  do not change. The space container adds both itself, so this works behind
  any proxy, Ingress controller or Gateway.
- The all-in-one image sends no `Strict-Transport-Security` for the web app
  and God Mode, and its Caddy now removes the one Spaces sends as well.

**Behaviour change: the list of sites that may embed a published board is now
validated.** Up to and including `0.7.0`, the list
(`contentSecurityPolicy.spaceFrameAncestors` on Kubernetes,
`HANGAR_SPACE_FRAME_ANCESTORS` in the all-in-one image's environment, `'self'`
by default) went into the Content-Security-Policy as it was given. On Compose
and Swarm the list could not be set at all before this release; it can now, as
the Compose and Swarm item under Migrations and compatibility describes. It now
accepts only:

- `'self'`;
- `'none'`, on its own;
- `https://host[:port]` origins, with a port from 1 to 65535. A host may start
  with a `*.` wildcard label followed by at least two more labels, as in
  `https://*.intranet.example.com`. Every host under that domain may then frame
  your boards, so use a wildcard only for a domain you control.

Separate the entries with spaces. A value with anything else is refused as a
whole:

- **The Helm chart refuses an invalid value** at `helm install` and
  `helm upgrade`, before anything is applied. The chart's schema also requires
  single spaces between entries, lowercase keywords and at most 2048
  characters. An upgrade with a value that `0.7.0` accepted and this release
  refuses fails until the value is corrected.
- **Compose, Swarm and the all-in-one image ignore an invalid value.** The
  space server applies `'self'` instead, so only this instance may frame the
  boards, and logs one warning that names the rejected entries.
- **Embedders must update** a list that names an `http://` origin, an address
  with a path, a bare `*`, another quoted keyword, or entries separated by
  commas or semicolons. Use the `https://` origin of the embedding page.
- **A sandboxed `<iframe>` needs `allow-popups` and
  `allow-popups-to-escape-sandbox`** in its `sandbox` attribute for the sign-in
  button of an embedded board. Without `allow-popups` the button does nothing;
  without `allow-popups-to-escape-sandbox` the new tab stays sandboxed and
  sign-in may fail in it.

**The API request log drops query strings, and the API activity log redacts
credentials and no longer stores response bodies.** The API server writes one request log line per
request, and one API activity log row per request made with an `X-Api-Key`:

- The request log line records the path without its query string. A path
  segment that carries a credential, such as the token of a password-reset
  link, is written as `[REDACTED]`.
- The uvicorn and gunicorn access logs, whose lines would carry the query
  string, are now turned off explicitly; earlier releases left them configured
  and silent only by accident of start-up order.
- In the API activity log, the path follows the same rule. Query parameters
  whose name marks a credential keep their name and have their value replaced
  with `[REDACTED]`; other parameters are kept. Headers whose name marks a
  credential (cookie, authorization, session, token, secret, password, CSRF,
  signature, a name ending in `key`, and similar) are redacted. `Referer` and
  `Origin` keep their address, with credentials in it redacted.
- A JSON request body is stored with the values under credential keys
  redacted at any depth, including sign-in, verification and invitation codes.
  A value under an address key (such as `next`, `redirect`, `url` or
  `callback`) keeps its address, without user name, password,
  credential parameters or fragment; a parameter inside it that was encoded
  more than once is replaced whole. The stored body is cut at 16 KiB. Any other
  body, and any body over 1 MiB, is stored only as its size.
- Behaviour change: the response body is no longer stored; the activity log's
  `response_body` is now always null.
- If redacting one field fails, that field is stored as `[REDACTED]` and the
  rest of the row is still written.

Log lines and activity log rows written before the upgrade are not rewritten.
The API server's request log lines from earlier releases may contain query
strings and password-reset tokens in the path, and API activity log rows from
earlier releases may contain these, credential headers other than `X-Api-Key`,
`Authorization` and `Cookie`, request bodies and response bodies. Activity log rows are deleted
after their retention period, 14 days by default
(`API_ACTIVITY_LOG_RETENTION_DAYS`).

**An image pasted before its work item exists is visible only to its uploader
until it is bound.** The create dialogs now upload such an image as a pending
image of the project, as the next section describes. The rules for these
images apply in the web app and on the API:

- **Only the uploader reads a pending image.** Anyone else reads it only
  through a work item that the uploader created in the same project, that
  embeds the image, that was saved at or after the image was uploaded and that
  the reader may see. A draft never makes an image readable to others.
- **Behaviour change: administrators can no longer read or delete another
  user's pending image.** Only the uploader deletes, restores or completes a
  pending image; anyone else, administrators included, gets the 404 a missing
  image gets.
- **Behaviour change: the bulk endpoint no longer moves an image from one work
  item or draft to another.** The bulk binding route,
  `/api/assets/v2/workspaces/<slug>/projects/<id>/<entity_id>/bulk/`, binds an
  image only when the caller uploaded it, it belongs to the target's project,
  and it is not bound yet or is already the target's. A work item target must
  be one the caller may see and edit, and a draft target must be the caller's
  own. One image in a request that breaks a rule binds nothing.
- **A conflicting concurrent bind gets 409.** When an image or its target
  changes while a bulk bind is running (another request binds it, or the target
  is removed), the bulk bind changes nothing and answers 409.
- **Behaviour change: creating an upload on the project asset endpoint is
  limited per user.** `POST /api/assets/v2/workspaces/<slug>/projects/<id>/`
  allows 60 uploads a minute per user by default and answers 429 above that. The API reads the limit from
  `ASSET_UPLOAD_RATE_LIMIT`; the published Compose file and the Helm chart do
  not pass that variable, so they use the default.

The i18next library is raised to 26.3.4, which fixes the advisory
GHSA-6jcc-5g8w-32mx in its resource merge. Hangar did not use the affected
path.

## Migrations and compatibility

**Pasting or dropping an image into the create work item and intake dialogs
works.** Up to and including `0.7.0`, an image pasted or dropped into the
description of the create work item dialog or the intake create dialog failed
with a 400, because the work item did not exist yet. The dialogs now upload the
image as a pending image of the project and bind it when the record is saved,
on every save path: create, create more and save as draft. The image is bound
only to a record of the kind it was uploaded for, a work item or a draft, and a
draft converted to a work item takes the pending images its description
embeds. If you change the dialog's project, the images the description shows
are copied into the new project, or dropped if they cannot be copied. A failed
binding is retried once; if it still fails, the record stays saved and a
warning says so. Saving waits for images that are still uploading.

**Copying works over plain http, and every copy action says whether it
worked.** Hangar is often served over plain http on a local network, where the
browser offers no clipboard API. The code block's copy button, the link
preview's copy button and the click-to-copy work item identifier did nothing
there. Copying now falls back to the browser's older copy command, without
moving focus or the editor's caret, so the next key lands where it would have.
The code block shows "Copied code" only after a successful copy and "Copy
failed" otherwise. Every copy action in the web app, Spaces and God Mode now
shows its success message only once the copy has worked, and an error message
when it failed, including the API token dialog, where a token is shown only
once.

**Compose and Swarm can now set `HANGAR_SPACE_FRAME_ANCESTORS` in
`plane.env`.** Up to and including `0.8.0-rc.1`, the published
`docker-compose.yml` did not pass the variable to the space server, so a value
set in `plane.env` had no effect on Compose or Swarm, and only the instance
itself could frame its boards. The `space` service now receives it, and no
other service does. `variables.env` has the key, empty by default, and an
empty value means `'self'`, so nothing changes unless you set it. The
accepted values are those the security item above lists.

- Wrap the value in double quotes, for example
  `HANGAR_SPACE_FRAME_ANCESTORS="'self' https://intranet.example.com"`.
  Compose reads `plane.env` as an env file, and `setup.sh` and `swarm.sh` also
  read it as shell. Without the double quotes, the single quotes around
  `'self'` and `'none'` are lost, and in a list with a space in it the text
  after the first space is cut off; when `setup.sh` and `swarm.sh` read the
  file as shell, they try to run that text as a command. `'none'` then reaches
  the space server as an invalid `none`, which falls back to `'self'`.
- The value must not contain `$`, a backtick or `\`, which both readers would
  expand or interpret. A valid value never needs them.
- A wildcard over a public suffix, such as `*.github.io` or `*.co.uk`, lets
  any tenant of that suffix frame your boards. Use a wildcard only for a domain
  you control.
- After changing the value, restart the services on Compose
  (`./setup.sh restart`) or redeploy the stack on Swarm.
- **Upgrade note:** if `plane.env` already contains the key, its value takes
  effect on upgrade, although it had no effect before. Check it before you
  upgrade. The upgrade keeps an existing value and adds the key, empty, where
  it is missing.

The other Content-Security-Policy settings (`HANGAR_CSP_*`) are still not
passed to any container on Compose and Swarm. See
[content-security-policy.md](../content-security-policy.md#configuration).

**Moving a workspace draft to a project from the UI works again.** In `0.7.0`
and `0.8.0-rc.1`, Drafts, Move to project, Add to project always failed with
"Failed to move work item to project. Please try again." The draft now becomes
a work item in the chosen project. A draft without a work item type gets the
project's default type, as a new work item does.

- Property values entered in the move dialog are saved on the new work item.
  The dialog checks required properties before it moves the draft.
- If the property values cannot be saved after the work item was created, a
  warning says so and asks you to set them on the work item. The draft has
  already been moved by then.
- Drafts do not keep work item properties. When property values have been
  entered, "Save to Drafts" warns that drafts do not keep them, and so does the
  confirmation after a draft is saved or updated. Set them when you move the
  draft to a project.

**No migration, and one value checked by the chart.** This release adds no
database or license migration compared with `0.7.0` or `0.8.0-rc.1`, and the
migrations lockfile is unchanged. The Helm chart's templates and Secrets do
not change. Its values schema now checks
`contentSecurityPolicy.spaceFrameAncestors`, as the security item above
describes; no other value changes. The chart is the same as in `0.8.0-rc.1`.
The Compose and Swarm deployment contract changes in one place:
`variables.env` gains `HANGAR_SPACE_FRAME_ANCESTORS`, empty by default, and the
published `docker-compose.yml` passes it to the `space` service, as the item
above describes. The file's other services, settings and variables stay as
they were. The file also changes as it does in every release: its header names
`v0.8.0`, and it pins the Hangar images to this release's digests. Each
release builds all seven Hangar images (`web`, `admin`, `space`, `live`, `api`,
`proxy` and the all-in-one `aio`) afresh, with the release's version and
refreshed Alpine packages, so every image digest changes. Of the application
code, compared with `0.7.0`:

- `space` carries the security headers, the embedding rules, the framed
  sign-in button and the headers on its static files;
- `web` carries the image paste in the create dialogs and the draft move to a
  project;
- `web`, `space` and `admin` carry the copy fallback and the copy messages,
  and i18next 26.3.4;
- `api` carries the request log and activity log redaction, the access logs
  that are turned off, the pending image rules, the bulk binding rules and the
  upload limit (the Celery workers, the scheduler and the migrator run the
  `api` image);
- the all-in-one image bundles them all, and its Caddy removes the
  `Strict-Transport-Security` header from Spaces responses;
- the `live` and `proxy` code is unchanged.

`setup.sh` and `swarm.sh` are unchanged since `0.7.0`, apart from the release
each names (`SCRIPT_RELEASE`), which the release workflow writes into them.
The in-app release notes in the web app name this release.

Of the application code, compared with `0.8.0-rc.1`, only `web` changes in
behaviour, with the draft move to a project; its new translations also ship in
the shared translation files of `space` and `admin`. The `live`, `api` and
`proxy` code is unchanged since `0.8.0-rc.1`. The Compose
file and `variables.env` change as described above.

Before you upgrade, check the list of sites that may embed your boards, as the
security item above describes, if you set one. On Compose and Swarm, also check
whether `plane-app/plane.env` already contains `HANGAR_SPACE_FRAME_ANCESTORS`:
its value takes effect on upgrade, as the Compose and Swarm item above
describes.

Upgrade from `0.7.0`. The installers pick `0.8.0` on their own as the latest
stable release, but the `0.7.0` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.8.0`, verifies it and changes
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
3. Run `./setup.sh upgrade`, as the owner of `plane-app/` or as root. It picks
   `0.8.0`, the latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, including `HANGAR_SPACE_FRAME_ANCESTORS`, then
   run `./setup.sh start`. Hangar stays down until you do. On Swarm, the
   upgrade redeploys the stack itself.
5. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release)
   before `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells
   you what to run.

Use the `v0.8.0` all-in-one image, which the `stable` tag now also points to,
or run `helm upgrade` with `--version 0.8.0` on Kubernetes. Neither needs a
further step once the embedding list is valid. Reload open web app and Spaces
tabs after the upgrade. Upgrading from a release older than `0.7.0`, including
`0.7.0-rc.1` and `0.7.0-rc.2`, also brings what the
[`0.7.0` notes](hangar-v0.7.0.md) and the releases before it describe; read
them first. In particular, the live server's logs from releases before
`0.7.0-rc.2` need the steps the `0.7.0` notes describe, and the `0.3.0` script
cannot replace itself and must be replaced by hand as the `0.4.0` notes show.

**If you run `0.8.0-rc.1`.** `0.8.0` is built from the `0.8.0-rc.1` source
plus the Compose and Swarm embedding setting and the draft move fix above, its
release notes and version. The upgrade from the candidate follows the same
steps: its script also refuses `0.8.0` as a newer release, so on Compose and
Swarm run `./setup.sh update-script`, back up, run `./setup.sh upgrade`, then
on Compose `./setup.sh start`. Check `HANGAR_SPACE_FRAME_ANCESTORS` in
`plane-app/plane.env` first, as for an upgrade from `0.7.0`. There is no
migration and no chart change; only the images, the Compose file and
`variables.env` change. Use the `v0.8.0` all-in-one image, or on Kubernetes run
`helm upgrade` with `--version 0.8.0`; the values need no change.

Product version is `v0.8.0`, Git tag `hangar-v0.8.0`, Helm chart version
`0.8.0`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.8.0`.

## Known limitations and rollback

`0.8.0-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.8.0`. The
previous stable release, for upgrades and rollback, is `0.7.0`. The release
pipeline qualifies the Compose upgrade from `0.7.0` before it publishes this
release: `0.7.0` is installed from its release assets, filled with data, backed
up, upgraded with this release's script, and the backup is restored into a
fresh installation.

God Mode, the published boards, the whole web app and the editor have the
upstream Plane 1.5.0 design. Upstream's restyled to-do checkbox is not taken
yet, so to-do lists keep their current checkboxes. The capacity screens stay in
English, as before. The web app's `custom` theme gets the light treatment of
the Hangar logo, which may not suit a dark custom palette. The recorded
upstream base stays Plane 1.4.0 with the 1.4.3 changes backported.

- An image pasted into a create dialog that is closed without saving stays a
  pending image of its project, readable only by its uploader. Nothing sweeps
  such images yet.
- The upload limit is read from `ASSET_UPLOAD_RATE_LIMIT`, which the published
  Compose file and the Helm chart do not pass, so on those deployments it stays
  at 60 a minute.
- On Compose and Swarm, `HANGAR_SPACE_FRAME_ANCESTORS` is the only
  Content-Security-Policy setting that can be set. The `HANGAR_CSP_*`
  variables are not passed to any container there.
- Drafts do not keep work item properties. Set them when you move a draft to a
  project, or on the work item afterwards.
- Some older images may no longer load on a published board, because the
  board serves only the images it shows: a description image that was never
  bound to a work item, an image pasted from one work item into another, and a
  comment image that was copied into another user's comment. They still load
  in the app for members who may see them.
- An image pasted into a comment that is never saved stays attached to its
  work item, readable under that work item's visibility, and is deleted with
  the work item. Nothing sweeps such images earlier.
- The PDF export's emoji are monochrome, without skin tones, and a character
  outside the basic plane that is not an emoji (some rare CJK characters, for
  example) prints as a missing glyph, as before.
- Live server logs written before `0.7.0-rc.2`, and API logs written before
  this release, keep whatever they recorded, as the `0.7.0` notes and the API
  log item above describe.
- A workspace admin who is a guest of a project may read that project's
  worklogs, and the server shows them the worklog entries. The web app's
  profile feeds and inbox decide from the project role alone, so they can hide
  such an entry from that admin; they never show one the server would refuse.
- Invitations sent before `0.4.0` have no recorded sender and stay with
  admins, as the `0.4.0` notes describe.
- Page history starts with the upgrade to `0.4.0` (or `0.4.0-rc.2`); edits
  made before that have no versions.
- A mention keeps the mentioned user's id in the stored text of a description
  or comment, so a visitor of a published board can tell that some account was
  mentioned, but nothing on the board turns the id into a name.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

The all-in-one image does not send `Strict-Transport-Security` itself, for the
web app, God Mode or Spaces; put it behind a proxy that adds it if you need it.

**Rolling back to `0.7.0`** needs no schema change and no change to the Helm
values: only the images change, and every embedding list this release accepts
is accepted there too. An all-in-one installation that follows the `stable`
tag has to name `v0.7.0` to roll back, because `stable` now points to
`0.8.0`. Everything created on this release stays readable
there, and images bound on this release stay bound. Rolling back brings back
the Spaces start page without `X-Content-Type-Options` and `Referrer-Policy`,
the board pages' older header set, an embedding list that is passed into the
policy unchecked, a sign-in page that the embedding sites may frame, static
files without those two headers, copy buttons that do nothing over plain http
and copy messages shown before the copy finished, the API request log with
query strings and password-reset tokens in the path, uvicorn and gunicorn
access logs that are configured again, activity log rows that store the query
string, credential headers other than `X-Api-Key`, `Authorization` and
`Cookie`, the request body and the response body as they were, the 400 when an
image is pasted into the create work item or intake dialog, and the bulk
endpoint that moves images between work items and drafts. On Compose and
Swarm it also brings back the Compose file that does not pass
`HANGAR_SPACE_FRAME_ANCESTORS`, so only the instance itself may frame the
boards whatever `plane.env` says, and in the web app the move of a workspace
draft to a project that always fails. Images pasted on this
release that are still pending (for example from a create dialog closed without
saving) become readable by every member of their project, guests included, and
can be deleted under `0.7.0`'s rules. The upload limit does not apply there. The release
check in this release's script never refuses an older release, so it does not
stand in the way of a rollback.
Rolling back to `0.8.0-rc.1` is not supported, because it is superseded.
