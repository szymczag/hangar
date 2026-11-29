## Security and privacy

**The live server's request logs no longer contain cookies, credential
headers or query strings.** Up to and including `0.6.0`, and in
`0.7.0-rc.1`, the live server wrote one log line per HTTP request with that
request's full headers and its query string. The lines therefore held the
browser's session cookie, other credential headers, among them the secret key
the API sends with its calls to the live server, and any token passed in a
query string. The request log line now records an allowlist only: the method,
the path without its query string or fragment, the HTTP version, the status,
the response time, and the `user-agent`, `content-type`, `content-length` and
`x-request-id` headers when they are present. Response headers and bodies are
not logged.

- Every entry the live server writes through its logger, including the
  request log and the collaboration server's own connection and document
  messages, now passes through a shared redaction step before it is written.
  It replaces credentials with `[REDACTED]` wherever they appear in the entry,
  in fields named after a cookie, token, secret, password or credential header
  at any depth, and in text such as header lines, cookie strings,
  authorization values, signed URL parameters and passwords in URLs. Logged
  objects themselves are never changed.
- The collaboration library also writes a few plain console lines of its own
  that bypass the logger and so are not redacted. They carry error messages and
  stack traces with connection and document identifiers and, for a failed load
  or save, the API request's method, path and status; they do not contain
  request headers, cookies or tokens.
- The PDF export's own logs used to go straight to the console, outside the
  shared logger. They now go through it, as JSON, and are redacted the same
  way.

> [!IMPORTANT]
> **Logs written before the upgrade are not rewritten.** Treat the live
> server's logs from every earlier release as sensitive, and every copy a log
> shipper or backup has taken of them: rotate or delete them, and restrict who
> can read what you keep. On Compose and Swarm they are the Docker logs of the
> `live` service, in the all-in-one image `/app/logs/access/live.log` and
> `/app/logs/error/live.err.log`, and on Kubernetes the logs of the `live`
> pods. If those logs may have been readable by someone other than your
> operators, also take the steps below.

- **Consider ending every session.** Sessions are kept in the database, so
  deleting them all signs every user out of the web app, Spaces and God Mode;
  they then sign in again. Run Django's shell in an `api` container:
  - Compose, from the folder that holds `setup.sh`:

    ```sh
    cd plane-app
    docker compose -f docker-compose.yaml --env-file plane.env exec api \
      python manage.py shell -c "from plane.db.models import Session; Session.objects.all().delete()"
    ```

  - Swarm, on the node that runs the `api` service:

    ```sh
    docker exec "$(docker ps -q -f name=<stack>_api | head -n 1)" \
      python manage.py shell -c "from plane.db.models import Session; Session.objects.all().delete()"
    ```

  - The all-in-one image. `docker exec` does not get the environment the
    container's services run with, so this command takes it from the
    container's first process. If you started the container with `--user`,
    pass the same `--user` to `docker exec`:

    ```sh
    docker exec -w /app/backend <container> python -c "import subprocess, sys; env = dict(item.split(b'=', 1) for item in open('/proc/1/environ', 'rb').read().split(b'\0') if b'=' in item); sys.exit(subprocess.call([sys.executable, 'manage.py', 'shell', '-c', 'from plane.db.models import Session; Session.objects.all().delete()'], env=env))"
    ```

  - Kubernetes, in an API pod, as the
    [Kubernetes guide](../kubernetes/README.md) describes.

- **Ending sessions does not revoke API tokens.** Hangar itself sends none to
  the live server. If your own integrations sent an `x-api-key` or
  `Authorization` header to it, rotate those tokens too.
- **Consider changing `LIVE_SERVER_SECRET_KEY`**, the key the API's worker
  sends to the live server:
  - On Compose and Swarm it is in `plane-app/plane.env`, and every Hangar
    application service carries it. Change it there, then restart all
    services: `./setup.sh restart` on Compose, and the Swarm script's
    `redeploy` action on Swarm (`./setup.sh redeploy` when it is installed as
    `setup.sh`, as the upgrade steps below assume).
  - In the all-in-one image, the start script takes the key from the
    container's environment first, then from `/app/plane.env`, then from
    `/app/data/secrets.env`, and writes the result into `/app/plane.env`.
    The robust way is to create the container again with
    `-e LIVE_SERVER_SECRET_KEY=<new value>` and the same `/app/data` volume,
    and to write the same value into `/app/data/secrets.env`: the start
    script does not store a value passed with `-e`, so the old key would come
    back if you later drop it. If you mount your own `/app/plane.env`, change
    the key in that file too. A plain restart of the same container keeps the
    old key, because its `/app/plane.env` already holds it.
  - On Kubernetes it is in the Secret named by `existingSecrets.live.name`
    (`hangar-live` by default). Change it there and restart the `live` and
    `worker` Deployments, as the Kubernetes guide describes.

**Behaviour change: editor links now accept only http, https, mailto and tel
addresses.** Up to and including `0.6.0`, the editor refused only
links that run script (`javascript:`, `data:`, `vbscript:`) and a few others
(`file:`, `about:`), and saved a link with any other scheme that the browser
could parse: `intent:`, `blob:`, `view-source:`, `ms-settings:`, `search-ms:`,
`ftp:` and the rest. Clicking such a link in the editor did nothing, but a
middle-click, a modifier-click or a read-only view handed the raw address to
the browser, which could open another application on the reader's machine.
The editor now keeps one allowlist for what it accepts, keeps and opens:
`http:`, `https:`, `mailto:` and `tel:`.

- The link field in the bubble menu and the link edit view refuse any other
  scheme and show an error, and automatic linking while you type no longer
  turns such an address into a link. Typing an address
  without a scheme still works: `example.com` and `localhost:3000` become
  `https://example.com` and `https://localhost:3000`.
- **Existing links with another scheme lose their link and keep their text.**
  This affects links already in descriptions, comments and pages, for example
  `ftp://files.example.com`, `slack://channel?id=…`, or a bare `host:port`
  such as `intranet:8080` that was saved without `https://`. The upgrade
  itself rewrites nothing and runs no migration: the stored content stays as
  it is until it is next converted. When the editor loads such a link from
  HTML, or someone pastes one, the text stays and the link is dropped; where a
  page still holds the link in its collaborative state, it is shown with an
  empty address and opens nothing. Content saved after that keeps the text
  without the address. A relative link (`/path`, `#anchor`) keeps working in
  the editor.
- If your workspaces rely on links to other schemes, find them before you
  upgrade and replace them with an `https://` address, or keep the address as
  plain text. Links typed in this release must use one of the four schemes.
- A page's PDF export applies the same allowlist, as the PDF export item below
  describes, and also prints a relative link as plain text.

The editor in the web app, in Spaces and in the live server's document
conversion all use the same rule. Raw input that hides a scripting scheme
behind tabs, newlines or leading control characters is refused before it is
parsed, as it already was for the link mark, and the link's `target` and
`rel` stay fixed.

**Hovering a link no longer writes inline event handlers into the page.** When
the pointer rested on a link, the editor copied the link preview's event
handlers onto the `<a>` element as `onkeydown` and `onpointerdown` attributes.
The enforced Content-Security-Policy refused to run them, but every hover sent
a Trusted Types violation report. The handlers are no longer applied; the
preview still closes on Escape and on a click outside it.

**The PDF export checks what it is asked for and what it prints, and draws
emoji from a bundled font.** A page's PDF export runs in the live server:

- **Request.** The live server took the workspace slug, page id and project id
  of an export request and put them into the paths of the requests it makes to
  the API, with the exporting user's own session, without checking them, so a
  crafted request could point those calls at another API path. Page and project
  ids must now be UUIDs, and a slug is refused if it contains `/`, `\`, `?`,
  `#`, `%`, a control character or a lone surrogate, or is `.` or `..`; such a
  request is answered with 400 before any API call. All three values are also
  encoded into every path the server builds. Workspaces whose slugs contain
  dots, which some older workspaces have, can still export.
- **Links.** A link in the page becomes a clickable
  link in the PDF only when its address is an `http`, `https`, `mailto` or
  `tel` URL. Any other address, including a relative one, which a PDF viewer
  would resolve against the file's own location, and a link without an
  address, is printed as plain text, without the link style. Up to and
  including `0.6.0`, the export turned every link's address into a clickable
  link in the PDF, whatever its scheme.
- **Callout emoji.** A callout stores its emoji as page content that anyone who
  may edit the page controls. The export now decodes it only through the check
  the Markdown serializer has used since `0.6.0`: exactly one emoji, from plain
  decimal code points. Anything else draws the default lightbulb, and none of
  the stored text is printed. That check now also refuses a value longer than
  any real emoji (more than 16 parts or 128 characters) before it does any
  work: a value with some 200,000 parts used to pass and then fail the whole
  export, and the Markdown serializer in the web app, Spaces and the live
  server, with a stack overflow. A single code point stored as a number, as the
  editor's HTML parser leaves it, is read correctly instead of failing.
- **Emoji names.** An emoji typed or picked in the
  editor is stored as its name, which is page content too. The export looks the
  name up in the editor's bundled emoji set, without any network access, and
  draws the emoji only when the result is exactly one emoji. A name the set
  does not know prints as `:name:` only when it is a plain shortcode (letters,
  digits, `_`, `+` and `-`, not a bare number, at most 64 characters), and
  otherwise prints nothing. The editor's Markdown serializer, in the web app,
  Spaces and the live server, follows the same rule: it used to write an
  unknown name into its output as it was stored, and now writes it only when it
  is such a plain shortcode, and otherwise leaves it out.
- **Mentions.** The export used to ask a mentions route that exists only in
  Plane's commercial API, got a 404 and printed `@user_mention`. It now reads
  the workspace member list, with the exporting user's own session and the
  API's existing role check, the same list the editor uses; a workspace guest
  gets the same reduced rows the web app already loads for them. The live
  server keeps only each member's id, display name and avatar address, and the
  PDF prints only the display names of users mentioned on a page the reader
  may open. No route, permission or API change.
- **Emoji font.** The `live` image now carries Noto Emoji, Google's monochrome
  emoji font, under the SIL Open Font License 1.1, with the licence beside it.
  The file is pinned by its SHA-256, which a test checks, and the image build
  fails if it is missing. The export reads it from disk; it does not use
  react-pdf's emoji image source, which would fetch an image per emoji from a
  CDN at export time.

**The legacy component libraries leave the code base.** The editor moves to
upstream's Propel components, described below, and the two Plane 1.4
component packages, `@plane/ui` and the old `@plane/propel`, are removed with
their Storybooks. With them go Headless UI, Popper, Blueprint, the Base UI
beta, framer-motion and Storybook: the lockfile loses their entries, and no
package is added or upgraded. The editor adds no new runtime dependency apart
from the in-repo `@makeplane/propel`. No inline script or style, `innerHTML`
or exception to the Content-Security-Policy is added, and the reviewed
inventories of script sinks are unchanged, except that Spaces loses one entry
(`eval` in lodash, which left its bundle with the old menus). The side-menu
drag and AI handles still draw their icons as SVG elements, never as markup,
and the image download and new-tab buttons keep `noopener,noreferrer`. This
removal changes no permissions.

## Migrations and compatibility

**The editor now uses the new upstream 1.5.0 design.** `0.6.0` moved every web
screen to the Propel components but left the editor's own controls on the
Plane 1.4 components. They now move to upstream Plane `v1.5.0`'s Propel
components, in the web app and in Spaces:

- The bubble menu: the block type, link and colour menus, the formatting and
  alignment buttons.
- The link preview and link edit popovers.
- The slash command, mention and emoji suggestion lists.
- The block menu behind a paragraph's drag handle.
- The table's column and row menus. Their handles are now buttons labelled
  "Column options" and "Row options" that you can reach and open with the
  keyboard; the colour section is a labelled group, open by default.
- The image toolbar and its alignment menu, which now shows the current
  alignment as pressed, and the full-screen image viewer, which the next item
  describes. An empty image block has a "Choose image" button beside its drop
  zone.
- The code block's copy button, which also shows when the block has keyboard
  focus.
- The callout colour picker and logo picker.
- The icons of the editor toolbar in pages, stickies, work item descriptions
  and comments, and in the comment box on published boards.

What the controls do is unchanged, apart from the link rule above and the
keyboard focus handling the next two items describe. Reload open web app and
Spaces tabs after the upgrade.

**The full-screen image viewer takes the keyboard, and the callout emoji
search keeps focus.** In pages and work item descriptions:

- Opening the viewer puts focus on its close button, and focus stays inside
  the viewer while it is open, also after clicking one of its buttons.
- Escape closes the viewer and returns focus to the button that opened it.
- `+` and `=` zoom in, `-` zooms out and `0` resets the zoom to 100%. These
  keys no longer reach the editor or an enclosing dialog, such as a work
  item's peek view; shortcuts with Ctrl, Cmd or Alt, such as the browser's own
  zoom, still go to the browser.
- At the zoom limits the zoom buttons are marked unavailable but keep focus.
- The "View image in full screen" button opens the viewer with Enter or Space.

The callout logo picker's emoji search keeps focus while you type and shows
its focus ring. The first candidate for this release, `0.7.0-rc.1`, did
neither: the editor pulled keyboard focus back out of the viewer as soon as it
opened, so Escape did not close it and `+`, `=` and `-` replaced the selected
image with the typed character until it was undone, and typed search text went
into the page instead of the emoji search.

**Keyboard focus returns to the editor after a callout colour, an image
alignment or the link view.** After you pick a callout's background colour,
focus goes back to the editor with the caret inside the callout's text, so the
next key you type lands there. If the caret was elsewhere, or the callout
itself was selected, the caret moves to the end of the callout's text instead
of the key replacing the callout. After you pick an image's alignment, focus
returns to the "Align image" button, not to the editor, because the image is
usually still selected there and the next key would replace it. When the link
preview or link edit view closes with focus inside it, after Enter, removing
or copying the link, Escape or the hover timeout, focus returns to the editor;
a click outside the view moves focus where you clicked, as before. In
`0.7.0-rc.2`, all three left focus on the page itself, so the next key could
be lost, or could replace a selected image or divider.

**A new comment takes a pasted or dropped image.** Pasting or dropping an
image into a work item comment that was not saved yet failed with a 400, and
so did copy-pasting an image that is already on the page into it, because the
comment had no id for the image to belong to. This happened in the web app on
work items and intake items. The image is now held on the work item until the
comment is saved, and is read under that work item's visibility from the
first request; when the comment is created, it is bound to that comment.
Binding is restricted, and the rules apply both in the web app and on
published boards:

- **Only the uploader may bind an image, and only to a comment they may edit
  on the same work item.** A comment's author, a project admin or a workspace
  admin who is a member of the project may edit it. An image that is pending
  on one work item, or already belongs to one comment, cannot be moved to
  another work item, project or comment, and nobody can claim someone else's
  pending image. One image in a request that breaks the rule binds nothing.
- **Uploading or duplicating an image into a saved comment needs the right to
  edit that comment and to see its work item.** Knowing a comment's id is
  not enough: a project member who may not edit the comment, or who cannot
  see its work item, cannot attach an image to it. A restricted guest's own
  older comment on a work item they can no longer see does not take new
  images; its text stays editable.
- **A published board can no longer move a user's images between comments.**
  Binding images to your own comment on a board accepts only images that are
  unbound, pending on that comment's work item, or already that comment's, and
  anchors them to the comment's work item, so who may read an image matches
  where it is shown.

These rules are checked on the general asset routes, the v2 project asset
upload, binding and duplication routes
(`/assets/v2/workspaces/<slug>/projects/<id>/…` and
`…/duplicate-assets/<id>/`) and the legacy `/file-assets/` upload, and on the
board's own. A request that is refused there gets the same 404 as a missing
comment or work item. An empty or malformed identifier is still
refused with a 400.

**Uploaded files follow the work item's visibility, and a published board
serves only the images it shows.** Every way of uploading a file to a work
item applies the same rule: an attachment, a description image or a comment
image is attached only to a work item the uploader can see, and a restricted
guest attaches files only to work items they created. Deleting, restoring,
completing or moving a file that belongs to a work item needs the same
visibility, so a restricted guest changes no file on a work item they cannot
see. What a refused request gets depends on the route:

- Uploading, duplicating, bulk binding and restoring a file, completing or
  deleting it on the project routes
  (`/assets/v2/workspaces/<slug>/projects/<id>/…`), and the legacy
  `/file-assets/` routes: a work item hidden from the caller gets the same 404
  as a missing one, and so does a file on it.
- Completing or deleting a file on the workspace route,
  `PATCH` and `DELETE /assets/v2/workspaces/<slug>/<asset_id>/`: a file on a
  work item hidden from the caller is refused with 403, and an id that does
  not exist gets 404.
- The work item's own attachment routes, `…/issues/<id>/attachments/` and the
  legacy `…/issues/<id>/issue-attachments/`: a restricted guest gets 403 for
  a work item they did not create, and the same 403 for an id that does not
  exist, so on these routes the answer does not tell them which work items
  exist.

None of this has changed since `0.7.0-rc.1`. **The `0.7.0-rc.1` notes were
inaccurate here**: they said that a hidden work item always gets the same 404
as a missing one.

A published board serves, to visitors without a session, only the images it
shows:

- the description images of the work items it lists;
- the images in its external comments, when comments are enabled on the
  board.

An image uploaded on the board for a comment that has not been saved yet is
visible only to its uploader until the comment is saved. Some older images may
no longer load on a published board; Known limitations below lists them.

**Pressing Escape in the emoji suggestions closes them.** Typing `:` and a
name opens the emoji list; pressing Escape there threw an error instead of
closing it. It now closes the list and keeps what you typed.

**A page's PDF export prints emoji, callout emoji and mentions.** Emoji in a
page's text, headings, links, code and title used to come out as broken
characters, a callout's emoji was printed as its decimal code points (such as
`128161`), and a user mention as `@user_mention`. The export now draws emoji
from the bundled font, a callout with an emoji shows that emoji, and a mention
shows the user's display name. An emoji typed or picked in the editor, which
the page stores as an emoji element, now prints too, in text, headings and
tables, with the formatting around it; up to and including `0.6.0` it was
left out of the PDF. An emoji whose name the editor's
set does not know prints as `:name:`. A removed member's mention still shows
their name. A mention that cannot be resolved prints `@user`. The font is
monochrome, so skin tones are not shown: `👍🏽` prints as 👍. Links are
clickable in the PDF only for `http`, `https`, `mailto` and `tel` addresses;
the others print as plain text.

**A page too large to save no longer leaves errors in every live server's
log.** When the API refuses to store a page because it is too large
(`content_too_large`), the live server closes that page for everyone, as
before. Each live server then also logged
`[UNHANDLED_REJECTION] Invalid typed array length` and
`❌ [FORCE_CLOSE] Document still in memory!`. The first came from the
Hocuspocus Redis extension decoding the server's own admin command as a
document message; that channel is now left to the handler meant for it, and a
document message that cannot be decoded is logged with its channel and size
and dropped. The second was a false alarm: a page cannot be unloaded while its
own save is still running, so the force close now leaves the unload to the
end of that save, which already did it. Other pages keep syncing and saving.

**No migration and no chart change.** This release adds no database or license
migration compared with `0.6.0`, `0.7.0-rc.1` or `0.7.0-rc.2`, and the
migrations lockfile is unchanged. The Helm chart's templates, values and
Secrets do not change. The Compose and Swarm deployment contract does not
change either: `variables.env` is the same, and the published
`docker-compose.yml` keeps its services, settings and variables. The file
itself does change, as it does in every release: its header names `v0.7.0`, and
it pins the Hangar images to this release's digests. Each release builds all
seven Hangar images (`web`, `admin`, `space`, `live`, `api`, `proxy` and the
all-in-one `aio`) afresh, with the release's version and refreshed Alpine
packages, so every image digest changes. Of the application code, compared with
`0.6.0`:

- `web` and `space` carry the editor's new design, the link rule, the link
  hover fix, the emoji suggestion fix, the image viewer's keyboard handling,
  the focus return after the callout colour, image alignment and link view,
  and the emoji name rule of the Markdown serializer, and `web` also drops two
  unused libraries;
- `live` carries the PDF export changes, the force-close fix, the editor's
  link rule and emoji name rule, and the request log allowlist and log
  redaction, and grows by about 2 MB for the emoji font;
- `api` carries the comment image upload and binding rules, the upload rules
  that follow the work item's visibility and the published board's image
  rules, and its visual test seed command adds a page for the editor's
  screenshot tests and still refuses to run unless `HANGAR_VISUAL_FIXTURES=1`
  is set (the Celery workers, the scheduler and the migrator run the `api`
  image);
- the all-in-one image bundles them all;
- the `admin` code is unchanged, and its built stylesheet only loses utility
  classes that nothing uses any more; the `proxy` code is unchanged.

Compared with `0.7.0-rc.2`, only `web` and `space` carry a code change: the
focus return after the callout colour, image alignment and link view. The
`live`, `api`, `admin` and `proxy` code is unchanged since `0.7.0-rc.2`.
`setup.sh` and `swarm.sh` are unchanged since `0.6.0`, apart from the release
each names (`SCRIPT_RELEASE`), which the release workflow writes into them. The
in-app release notes in the web app name this release.

Upgrade from `0.6.0`. The installers pick `0.7.0` on their own as the latest
stable release, but the `0.6.0` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.7.0`, verifies it and changes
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
   `0.7.0`, the latest stable release.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, then run `./setup.sh start`. Hangar stays down
   until you do. On Swarm, the upgrade redeploys the stack itself.
5. Rotate or delete the live server's logs written before the upgrade, and
   decide about sessions, API tokens and `LIVE_SERVER_SECRET_KEY`, as the
   first item of these notes describes.
6. For later releases, run `./setup.sh update-script` (or
   `HANGAR_RELEASE=<release> ./setup.sh update-script` for a named release)
   before `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells
   you what to run.

Use the `v0.7.0` all-in-one image, which the `stable` tag now also points to,
or run `helm upgrade` with `--version 0.7.0` on Kubernetes. Neither needs a
further step for the upgrade itself; deal with the live server's logs as in
step 5. Reload open web
app and Spaces tabs after the upgrade. Upgrading from a release older than
`0.6.0`, including `0.6.0-rc.2`, also brings what the
[`0.6.0` notes](hangar-v0.6.0.md) and the releases before it describe; read
them first. In particular, the `0.3.0` script cannot replace itself and must be
replaced by hand as the `0.4.0` notes show.

**If you run `0.7.0-rc.1` or `0.7.0-rc.2`.** `0.7.0` is built from the
`0.7.0-rc.2` source plus the focus return fix above, its release notes and
version. The upgrade from either candidate follows the same steps: the
candidate's script also refuses `0.7.0` as a newer release, so on Compose and
Swarm run `./setup.sh update-script`, back up, run `./setup.sh upgrade`, then
on Compose `./setup.sh start`. There is no migration and no chart change; only
the images change. On Kubernetes, run `helm upgrade` with `--version 0.7.0`.
From `0.7.0-rc.1`, also deal with the live server's logs as in step 5; the
`0.7.0-rc.2` live server already writes the request log described above.

Product version is `v0.7.0`, Git tag `hangar-v0.7.0`, Helm chart version
`0.7.0`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.7.0`.

## Known limitations and rollback

`0.7.0-rc.1` and `0.7.0-rc.2` were the release candidates for this release
and are superseded by it; do not install them, and upgrade an installation on
either of them to `0.7.0`. The previous stable release, for upgrades and
rollback, is `0.6.0`. The release pipeline qualifies the Compose upgrade from
`0.6.0` before it publishes this release: `0.6.0` is installed from its
release assets, filled with data, backed up, upgraded with this release's
script, and the backup is restored into a fresh installation.

Links with a scheme other than `http`, `https`, `mailto` or `tel` lose their
link when their content is next converted, as the link item above describes.
This is intended. Content that was saved without the link on this release
keeps the text without it, also after a rollback.

God Mode, the published boards, the whole web app and now the editor have the
new design. Upstream's restyled to-do checkbox is not taken yet, so to-do lists
keep their current checkboxes. The capacity screens stay in English, as
before. The web app's `custom` theme gets the light treatment of the Hangar
logo, which may not suit a dark custom palette. The recorded upstream base
stays Plane 1.4.0 with the 1.4.3 changes backported.

- Some older images may no longer load on a published board, because the
  board now serves only the images it shows: a description image that was
  never bound to a work item, an image pasted from one work item into another,
  and a comment image that was copied into another user's comment. They still
  load in the app for members who may see them.
- Pasting or dropping an image into the description in the create work item
  dialog, or in the intake create dialog, still fails with a 400, because the
  work item does not exist yet and there is nothing to hold the image on. Add
  the image after the work item is created. This is a follow-up.
- An image pasted into a comment that is never saved stays attached to its
  work item, readable under that work item's visibility, and is deleted with
  the work item. Nothing sweeps such images earlier.
- The PDF export's emoji are monochrome, without skin tones, and a character
  outside the basic plane that is not an emoji (some rare CJK characters, for
  example) prints as a missing glyph, as before.
- Live server logs written before the upgrade keep whatever they recorded, as
  the first item above describes.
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

The all-in-one image does not send `Strict-Transport-Security` itself; put it
behind a proxy that adds it if you need it.

**Rolling back to `0.6.0`** needs no schema change and no change to the Helm
values: only the images change. An all-in-one installation that follows the
`stable` tag has to name `v0.6.0` to roll back, because `stable` now points to
`0.7.0`. Everything created on this release stays readable there. A link
dropped from content that was saved on this release does not come back. Rolling
back brings back the editor's Plane 1.4 controls, links with any scheme that
parses, the inline handler attributes and Trusted Types reports on link hover,
the error on Escape in the emoji suggestions, the 400 when a new comment takes
an image, the looser rules for binding images to comments, the unchecked export
request, the PDF export that prints emoji as broken characters, callout emoji
as code points and mentions as `@user_mention`, leaves out emoji typed in the
editor and makes every link clickable, the callout value that can fail the
export, the Markdown serializer that writes an unknown emoji name unchecked,
and the unhandled rejection and "still in memory" errors in the live server's
log when a page is too large to save. It also brings back the live server's
request log with full request headers, cookies included, and query strings, so
its logs become sensitive again. The upload and published-board image rules of
this release do not apply there. The release check in this release's script
never refuses an older release, so it does not stand in the way of a rollback.
Rolling back to `0.7.0-rc.1` or `0.7.0-rc.2` is not supported, because they are
superseded.
