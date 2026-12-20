## Security and privacy

`0.9.7` is a security and maintenance release. These notes cover everything
it brings compared with `0.9.6`: the restricted-guest rule applied to more of
the API, a God Mode that accepts only its own sign-in and longer sign-in
codes, tighter rules for invitations and for writes inside a project, a Spaces
short link that works only for project members, bounds on collaboration
sockets, and fixes to
assets, reactions, published boards, the API activity log, page saves and the
live server's shutdown. Its release candidate, `0.9.7-rc.1`, had the same
code; only the in-app release notes, the stack test summary under known
limitations and one clarification about the editor's save over HTTP are new.

**Restricted guests see only their own work items in more places.** A
restricted guest is a project guest in a project whose setting that lets
guests view all work items is off; such a guest sees only the work items they
created. That rule is now defined once in the API and applied to the places
below. They follow upstream Plane (d1af232b10, ab208a23cb, 77b9d20e2c,
4578ee31b4, 258e03cbcf, 8fb6fa0d8c, 541a36abc8, 7e63d6f9ab, b0bb025921 and
69b1f23990), adapted. Now:

- analytics, saved analytics, the default analytics, the analytics export and
  the project stats count only the work items the guest may view. Advanced
  analytics, at workspace and at project level, leave out every project where
  the caller is a restricted guest, because they also count cycles, modules,
  pages and views. A workspace admin or member who is a restricted guest of a
  project is limited in the same way;
- an epic created by someone else answers 403 to a restricted guest, as a work
  item does, and the bulk epic list leaves such epics out;
- a restricted guest gets 403 when listing, adding or removing reactions on a
  work item they did not create, on the work item and the epic routes;
- a user who cannot view a work item gets no notification, notification email
  or mention subscription for it. The mention itself is still recorded. Emails
  about a mention in a description now go to the mentioned user;
- the user activity feed, the workspace dashboard (its overdue and upcoming
  lists and its counts) and the recently visited list show only work items and
  other entries the user can still view. This also applies to a former member
  of a project. A recent entry the user can no longer view shows as empty;
- an image in a public page is served only through a linked project where the
  reader is not a restricted guest;
- relations follow the rule on both sides. The relation list, the related work
  items expanded in work item and epic responses, and the work item export
  include only related work items the caller (or the exporter) may view. New
  relations to work items the caller cannot view are dropped, and removing
  such a relation answers 404, like a missing one;
- the work item search counts a work item given as its starting point only
  when the caller may view it; an unknown one answers 200 instead of a server
  error;
- a work item link (`/api/workspaces/<slug>/work-items/<PROJ>-<n>/`) to a
  project the caller is not a member of answers 404, the same as a missing
  project, instead of 403;
- label and state writes and leaving a workspace check the caller's role
  before they touch the cache.

A soft-deleted project membership no longer counts as membership anywhere the
rule applies, and the user profile counts no longer count a work item twice
for such a row. Only a project deletion leaves such a row, so no reachable
state changes.

**God Mode accepts only its own sign-in, and sign-in codes have 8 digits.**
These follow upstream Plane 447733148f, d01950a222, 6a684a732f, cb8d8935f6,
c2b4cc8d73, 3eb09f693f and 221acb411d, adapted. Now:

- on God Mode paths, a signed-in session counts only if the God Mode sign-in
  marked it as a console session. Any other session sent as the God Mode
  cookie, such as an application session, is treated as signed out, also with
  `ADMIN_WEBAUTHN_REQUIRED=0`. Console sessions opened before the upgrade
  carry no mark, so each administrator is signed out of God Mode once, as the
  thirteenth upgrade note says;
- sign-in codes sent by email and email-change codes have 8 digits instead
  of six. A 6-digit code issued before the upgrade still works until it
  expires;
- `next_path` must also pass its checks once fully percent-decoded (at most
  three rounds of decoding), and the Gitea error redirects check it too;
- signing in applies accepted workspace invitations only. A project invitation
  is accepted only through its link, by the signed-in invitee. Before, a
  verified user who had joined a project through its link could fail every
  later sign-in with a server error;
- creating workspace or project invitations needs `emails` as a list of
  entries, each with an email and a role of 5, 15 or 20. A role given as a
  digit string such as `"15"` is accepted, and an entry without a role invites
  a guest. Anything else gets 400 instead of a server error;
- creating a personal API token waits for a proof of the account's email
  address that is in progress. If that proof finished after the request was
  authenticated, the request gets 401 and no token is created, so no active
  token outlives the proof. Instance administrators, whose access the proof
  does not end, are not refused;
- the `create_instance_admin` management command refuses an account whose
  email address is not verified unless `--allow-unverified-email` is passed,
  and then prints a warning;
- in the web app, an invitation link whose workspace slug or invitation id is
  malformed shows "This invitation link is not active anymore." and sends no
  request. Accept, Ignore and the redirect after Accept use the checked values
  from the link, and every invitation path is encoded;
- the God Mode sign-in and setup forms no longer show text taken from the
  address. The setup form now names the real setup errors, such as an
  administrator who already exists, an invalid email address or a weak
  password.

**Writes inside a project keep to the roles that own them.** Each rule follows
upstream Plane: 96efe314cc, 5468ae375a, fa27712128, fd227964cd, 939b8c6ee8,
9791d5184b, 49de6c6282, 810f850d2f, de3b1b9b68 and 4255b8a2b5. Now:

- only the page's owner or a project admin may set, change or clear a page's
  parent; another project member gets 400 and the page keeps its parent.
  Sending the current parent with other edits is allowed;
- a cycle update cannot delete the cycle or rewrite its progress snapshot. A
  completed cycle accepts only a `sort_order` change, in the app and in the v1
  API; the other fields in the request are ignored. v1 cycle updates now
  accept `sort_order` (absolute value up to 1e9);
- a v1 cycle's `owned_by` must be an active member of the cycle's project, on
  create and on update; otherwise the answer is 400;
- adding project members accepts only a member id and a role of 5, 15 or 20
  (the default is 5). Any other role, an invalid id, a member listed twice, or
  a user who is not an active member of the workspace gets 400, and nothing is
  written; before, that last case was a server error. A workspace guest stays
  a project guest. Re-adding an active member cannot change the role of
  someone whose project role is equal to or higher than the requester's,
  unless the requester is a workspace admin;
- a workspace guest named project lead when a project is created joins it as
  a guest, not an admin;
- a project can link only its own estimate, or none; linking any other
  estimate gets 400. The workspace estimates list returns only estimates of
  projects the caller can see;
- deleting a work item takes with it only the sub-work items the deleter may
  delete. If the deleter is not an admin, sub-work items that someone else
  created are detached from it and stay in the project; each detached item
  records a parent change in its activity. The same applies to deleting an
  intake item or an epic. Admins keep the full cascade;
- the workspace views route edits and deletes only workspace views; a project
  view's id there is 404;
- the project label list needs an active project membership;
- an intake item's `duplicate_to` must be a work item of the same project, in
  the app and in the v1 API; otherwise 400. A v1 intake update needs the work
  item's creator, a project admin, or a workspace admin who is in the project;
  other project members get 403, and a guest who did not create the item
  still gets 400.

**The Spaces short link opens a board only for project members.** The short
link `/<workspace>/<project>` turns a project into its published board, and it
now does so only for a signed-in, active member of that project. This follows
upstream Plane 0da3b33f07, adapted. Now:

- the lookup behind it needs a session; without one it answers 401;
- a signed-in caller who is not an active member of the project gets 404, the
  same answer as for a project that is not published. This includes a
  workspace admin who is not a member, an inactive member and a member of
  another project;
- the `anchor` field of the workspace project list, and of a duplicated
  project, is empty for the same callers; project members see it as before;
- in Spaces, the short link sends a project member to the board and keeps
  `board` and `peekId`; it sends a visitor without a session to sign-in and
  back; any other refusal, and a framed page without a session, shows not
  found;
- the board link `/issues/<anchor>`, which the **Publish** dialog shows and
  copies, and everything served under it are unchanged.

**Live bounds collaboration sockets until a page is authorized.** This follows
upstream Plane 9f026aa1fb, adapted. Now:

- a collaboration socket on which no page is authorized within 10 seconds is
  closed (code 1008);
- what a socket sends for pages that are not open on it stays bounded for the
  socket's life: more than 1 MiB queued, or more than eight such pages, closes
  it;
- every WebSocket frame is limited to 10 MiB, twice the API's default request
  limit. Live does not read `FILE_SIZE_LIMIT`, so raising that does not raise
  this limit;
- after the live server refuses an editor's authentication, the editor pauses
  instead of retrying with the same credentials; focus and the network coming
  back try again.

**Older assets follow the rules of the project they belong to.** An asset
stored without a project but attached to a work item or a comment now belongs
to that work item's project. This follows upstream Plane 4283491d40,
4faa259dd3 and 038db35fdb, adapted. Now:

- reading or changing such an asset needs an active membership of that
  project, from a workspace admin too, then passes the restricted-guest rule,
  and changing it also needs the uploader, a workspace admin or a project
  admin. Being the uploader or a workspace admin is no longer enough on its
  own, and an active member of the project reads it like the project's other
  assets;
- if the work item or comment does not resolve in the workspace, access is
  refused;
- an asset attached to neither keeps the workspace-level rule, and page assets
  keep their own rule;
- a workspace export's stored file name now carries the full export token.
  Earlier exports keep their recorded name and expire as before.

**Published boards show visitors only their own intake items.** This follows
upstream Plane d4927205c3, adapted. On a published board a signed-in visitor
lists and opens only the intake items they submitted, and only through that
board's intake; anything else answers 404. Comment and comment reaction lists
include only comments on work items the board shows (not drafts, archived or
triage items), and such hidden comments take no new reactions. The Spaces app
does not show the intake list, so nothing on screen changes.

**A reaction is stored only as an emoji.** A reaction must be one emoji
written as its decimal code points joined by `-`, which is what the reaction
pickers send, with at most 16 code points. Any other value gets 400 and is not
stored. This applies to work item and comment reactions in the app and on
published boards. Reactions already stored are not changed and still show.
This follows upstream Plane abe26893cd, with a tighter check.

**The API activity log records only requests with a valid API key.** A request
whose `X-Api-Key` is unknown, inactive or expired, or that reaches a route the
key does not authenticate, no longer writes an API activity row. Bulk cache
invalidation now walks Redis with SCAN instead of KEYS, which blocked Redis
while it ran, and matches each key only to itself. These follow upstream Plane
bb466c10b7 and 0c7325d5a0.

**The image buttons in the editor open only web and blob addresses.** The
image toolbar's Download button and the full-screen viewer's Download and
"Open in new tab" buttons open the image in a new tab with no link back to
the page, and only when its address is `http:`, `https:` or `blob:`; any other
address opens nothing. The images these buttons get today all have such
addresses, so nothing a user can open changes. The window settings follow
upstream Plane 67c9d5ad82.

**The forgot-password page clears the email from its address.** In the web
app and in Spaces, a forgot-password address that carries `?email=` (only a
link typed or shared by hand does) still fills in the field, and the page
then removes the email from the address bar and the browser history entry.

**Imports limit JSON nesting.** The import formatters read CSV and XLSX cells
and JSON documents with the same 256-level nesting limit as API requests. A
cell nested deeper stays text, and a document nested deeper is refused like a
malformed one. No route reaches the importer yet.

**A page save refused because the page is locked or archived says so.** When
the API refuses a page save because the page is locked or archived, the live
server tells the editor which, and the web app marks the page read-only and
shows a banner naming the reason, whether or not the live connection is up.
Nothing is sent again until the page is unlocked or restored. Before, the save
failed without notice and the page stayed editable while nothing was saved.

**Live stops promptly and editors ride out a restart.** On a stop, the live
server now closes every collaboration connection with code 1012, stores every
open page and exits within its shutdown deadline, instead of waiting for that
deadline with any editor connected and exiting with an error. Open editors
keep reconnecting until the connection has been lost for 60 seconds and at
least three attempts have failed, instead of giving up after about three
seconds. While the live server stays down, the editor's save over HTTP starts
only once it gives up, so after about a minute instead of a few seconds. The
deadline is the new `LIVE_SHUTDOWN_TIMEOUT_SECONDS` setting; the
second section says where it is set.

No other security or privacy behaviour changes.

## Migrations and compatibility

**Upgrade notes.** Read these before you upgrade:

1. **The Spaces short link now works only for signed-in project members.**
   Anonymous visitors who open `/<workspace>/<project>` are asked to sign in,
   and anyone who is not a member of the project then sees "not found". To
   share a published board with people outside the project, or with anyone
   who is not signed in, use the board link `/issues/<anchor>`, which the
   **Publish** dialog shows and copies and which works as before. Embeds that
   use the short link must switch to the board link: in a frame, the short
   link always shows "not found" to a visitor without a session.
2. **Restricted guests and former members see less.** Reactions on work items
   they did not create are refused; they no longer get notifications or emails
   for such work items; their activity feed, recently visited list and
   workspace dashboard drop work items they can no longer view, so the
   dashboard counts follow the same rule and can be lower than before; an image
   in another user's public page is no longer served to them through a linked
   project where they are restricted guests, though another linked project
   where they are not still serves it; and analytics
   and epics count only the work items they created, while advanced analytics
   and charts show nothing for a project where they are restricted guests.
   Admins, members and guests who may view all work items see what they saw
   before.
3. **A work item link to a project the caller is not a member of answers 404
   instead of 403.** Integrations that told the two answers apart get 404 for
   both.
4. **Relations, search and intake follow work item visibility.** Relations to
   work items the caller cannot view are no longer listed, expanded or
   exported, and new relations to them are dropped: the request answers 201
   with the relations that were kept. Removing such a relation answers 404. A
   `duplicate_to` outside the intake item's project now answers 400 in both
   APIs. Existing intake items whose `duplicate_to` already points to a work
   item of another project keep it and keep showing it; nothing cleans them
   up. A v1 intake update by a project member who did not create the work
   item now answers 403 (a guest still gets 400), so integrations that
   triage intake with a member's API token need a project admin's or
   workspace admin's token.
5. **Adding project members and linking estimates refuse more requests.**
   Naming a user who is not an active member of the workspace now gets
   400; before, it was a server error. Roles other than the integers 5, 15
   and 20, and a member listed twice, are refused too. A project admin who is
   not a workspace admin can no longer change another project admin's role by
   adding them again. A workspace guest named project lead when a project is
   created now joins as a guest; existing memberships are not changed. A
   project update that names another project's estimate gets 400, and the
   workspace estimates list can be shorter than before.
6. **Cycle and page writes refuse more requests with 400.** In the v1 API, a
   cycle's `owned_by` must name an active member of its project, also in an
   update that resends the current owner after that person left the project.
   An update of a completed cycle changes only `sort_order` and ignores the
   rest. In the app, only a page's owner or a project admin can move a page
   under another page or out from under one; others get 400.
7. **Deleting a work item no longer takes other people's sub-work items with
   it.** When a project member who is not an admin deletes a work item, its
   sub-work items created by other people stay in the project without a
   parent. The same applies to intake items and epics. Admin deletes are
   unchanged. A project view can no longer be edited or deleted through the
   workspace views route, and removed project members no longer see the
   project's labels.
8. **Reactions that are not an emoji get 400.** Integrations that post
   reactions must send the emoji's decimal code points joined by `-`, as the
   web app does.
9. **Older work item and comment assets need project membership.** An
   uploader who has left the project, and a workspace admin who is not a
   member of it, can no longer read or change such an asset; an active member
   of the project can now read it.
10. **The API activity log no longer has rows for refused API keys.** If you
    looked for requests with unknown, inactive or expired keys in that log,
    they are no longer recorded there.
11. **On Kubernetes, the chart checks the live shutdown deadline against the
    termination grace period.** The new value `live.shutdownTimeoutSeconds`
    (default `50`, 3 to 300) must be at least 2 seconds below
    `podDefaults.terminationGracePeriodSeconds` (default `60`), or the chart
    refuses to render. If your values set the grace period below 52 seconds,
    lower `live.shutdownTimeoutSeconds` with it before you upgrade.
12. **A single page edit larger than 10 MiB closes the editor's collaboration
    socket.** This applies to every deployment. Live does not read the API's
    request limit, so raising `FILE_SIZE_LIMIT` (Compose, Swarm and the
    all-in-one image) or `application.fileSizeLimit` (Helm chart) above
    10 MiB does not raise this limit.
13. **Every God Mode administrator is signed out of God Mode once.** Console
    sessions opened before the upgrade lack the mark that God Mode now
    requires, so each administrator signs in to God Mode again after the
    upgrade (with `ADMIN_WEBAUTHN_REQUIRED` on: password, then security key).
    Application sessions are not affected. See
    [God Mode second factor](../god-mode-second-factor.md).
14. **Sign-in and email-change codes have 8 digits.** Update any instructions
    for your users that say 6. A 6-digit code issued before the upgrade still
    works until it expires.
15. **Signing in no longer applies project invitations.** A project invitee
    accepts with the link in the invitation email while signed in; accepted
    workspace invitations are applied at sign-in as before.
16. **Creating invitations refuses malformed requests with 400.** Integrations
    that create workspace or project invitations must send `emails` as a list
    of entries with an email and a role of 5, 15 or 20; an entry without
    `role` invites a guest, and an unknown role or another shape is refused.
17. **`create_instance_admin` needs `--allow-unverified-email` for an account
    whose email address is not verified.** Scripts that promote such an
    account have to pass the flag, and the command then warns.
18. **Malformed invitation links show as not active.** A link whose workspace
    slug or invitation id is malformed shows "This invitation link is not
    active anymore." and makes no request. The links Hangar sends always pass
    this check.

No migration. This release adds no database or license migration compared
with `0.9.6`, and the migrations lockfile is unchanged, so the upgrade needs
no downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.6`.

One optional setting is new. `LIVE_SHUTDOWN_TIMEOUT_SECONDS` (whole seconds, 3
to 300) bounds the live server's shutdown; Live refuses to start with any
other value. The Compose file's `x-live-env` block gains
`LIVE_SHUTDOWN_TIMEOUT_SECONDS: ${LIVE_SHUTDOWN_TIMEOUT_SECONDS:-25}`, so Live
gets 25 seconds unless `plane.env` sets another value, below the live
service's 30-second `stop_grace_period`; if you set a longer value in
`plane.env`, raise `stop_grace_period` with it. Without the setting, as in the
all-in-one image, Live uses 7 seconds, below the 10-second default stop
timeout of Docker and Podman. The upgrade adds nothing to `plane.env`, and the
services, `variables.env` and the installers' questions are those of `0.9.6`.
The Compose file changes as it does in every release: its header names
`v0.9.7`, and it pins the Hangar images to this release's digests. The
Helm chart gains `live.shutdownTimeoutSeconds`, which renders as
`LIVE_SHUTDOWN_TIMEOUT_SECONDS` in the Live ConfigMap; the rest of its
templates, schema, values and Secrets are those of `0.9.6`. The Kubernetes
guide describes the shutdown under [Live
shutdown](../kubernetes/README.md#live-shutdown).

The upstream base is now recorded as Plane 1.5.0, by assessment: its changes
were absorbed area by area, and the in-app build dialog says "Built on Plane
1.5.0". The upstream revision is unchanged.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.6`:

- `api` carries the God Mode session, code, `next_path`, invitation, API
  token, `create_instance_admin`, work item, project, asset, reaction,
  published board, API activity log, cache and import rules above (the
  Celery workers, the scheduler and the migrator run the `api` image);
- `live` carries the socket bounds, the prompt shutdown and the message for a
  save refused because the page is locked or archived;
- `web` carries the invitation link check, the locked or archived page
  banner, the forgot-password address fix, and the editor's reconnect and
  image button changes. The in-app release notes name this release;
- `space` carries the short link rule, the forgot-password address fix, the
  8-digit code placeholder and the editor's image button change;
- `admin` carries the God Mode sign-in and setup form changes;
- the `proxy` code is unchanged;
- the all-in-one image bundles all of these.

The rest of the change is tests and CI: stricter guards on exception text,
on stored uploads and on JSON nesting in serializers, and the importer test
jobs run against an object store that never resolves. They change nothing in
a running deployment.

Upgrade from `0.9.6`, after reading the upgrade notes above. The installers
pick `0.9.7` on their own as the latest stable release, but the `0.9.6`
script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.7`, verifies it and changes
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
   `0.9.7`, the latest stable release.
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

Use the `v0.9.7` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.7`, after checking the
termination grace period as the eleventh upgrade note says; the workers need
not be stopped first. Upgrading from a release older than `0.9.6`, including
`0.9.6-rc.1` and `0.9.6-rc.2`, also brings what the
[`0.9.6` notes](hangar-v0.9.6.md) and the releases before it describe; read
them first. In particular, the first proof of an account's email address that
`0.9.6` introduced ends the account's earlier sessions and personal API
tokens, an upgrade from `0.9.3` or earlier must check every rate setting
against the first upgrade note of `0.9.4`, and an upgrade from `0.8.0` or
earlier stops the workers before the API, as the
[`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.7-rc.1`, nothing changes but the version: `0.9.7` is built
from the `0.9.7-rc.1` source with its own release notes, and no application
code, chart, value or setting changes since that candidate. Upgrade by the
stable path above, because the candidate's script refuses `0.9.7` as a newer
release: on Compose and Swarm run `./setup.sh update-script` first, back up,
run `./setup.sh upgrade`, then on Compose `./setup.sh start`. Use the
`v0.9.7` all-in-one image, or on Kubernetes run `helm upgrade` with
`--version 0.9.7`; only the images and the version change, and the values
need no change. Administrators who signed in to God Mode on `0.9.7-rc.1` stay
signed in.

Product version is `v0.9.7`, Git tag `hangar-v0.9.7`, Helm chart version
`0.9.7`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.7`.

## Known limitations and rollback

`0.9.7-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.7`.

A Compose upgrade test of a populated installation from `0.9.6` to
`0.9.7-rc.1` passed. Every image matched the release, no migration ran,
`plane.env` changed only in its release version, the Compose file gained only
`LIVE_SHUTDOWN_TIMEOUT_SECONDS` besides its header and image pins, and the
services came up healthy without restarts. On `0.9.7-rc.1`, the Spaces short
link, the work item link, the restricted-guest rules, the project write rules,
the invitation, code and `next_path` rules, `create_instance_admin` and the
live socket bounds behaved as these notes describe; `0.9.6` failed the same
checks. The God Mode session opened before the upgrade was signed out, the
application session stayed signed in, and a new God Mode sign-in worked. A
stop of the live server with an editor connected took about a second and
exited cleanly, and the editor reconnected on its own. The test found no new
limitation.

The previous stable release, for upgrades and rollback, is `0.9.6`. The
release pipeline qualifies the Compose upgrade from `0.9.6` before it
publishes this release: `0.9.6` is installed from its release assets, filled
with data, backed up, upgraded with this release's script, and the backup is
restored into a fresh installation.

The known limitations of `0.9.6`, which its
[release notes](hangar-v0.9.6.md#known-limitations-and-rollback) list, still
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
  mount your own `/app/plane.env` to set it.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

Intake items whose `duplicate_to` already points to a work item of another
project keep that link after the upgrade, as the fourth upgrade note says.

**Rolling back to `0.9.6`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: the `0.9.6` chart
accepts and ignores `live.shutdownTimeoutSeconds`, and the `0.9.6` Compose
file ignores `LIVE_SHUTDOWN_TIMEOUT_SECONDS`. On Compose run
`HANGAR_RELEASE=v0.9.6 ./setup.sh upgrade` and then `./setup.sh start`; on
Swarm run `HANGAR_RELEASE=v0.9.6 ./swarm.sh upgrade`; use the `v0.9.6`
all-in-one image (an installation that follows the `stable` tag has to name
`v0.9.6`, because `stable` now points to `0.9.7`); on Kubernetes run
`helm upgrade` with `--version 0.9.6`, which removes the setting from the Live
ConfigMap. The release check in this release's
script never refuses an older release, so it does not stand in the way of a
rollback. Everything created on this release stays readable there.

God Mode sessions opened on this release keep working after a rollback,
because `0.9.6` ignores the console mark. Console sessions opened on `0.9.6`
after the rollback carry no mark, so upgrading again signs each administrator
out of God Mode once more. New sign-in and email-change codes have 6 digits
again; an 8-digit code sent before the rollback still works on `0.9.6` until
it expires, because the code is compared as stored, and only the form's
example still shows six digits.

A rollback does not undo what this release did to data. Sub-work items that a
delete detached stay without a parent, relations it dropped were never
stored, and reactions it refused were never stored.

Rolling back brings back:

- God Mode sessions that need no console mark, project
  invitations applied at sign-in (with the sign-in failure for a verified
  user who joined a project through its link), a server error for a
  malformed invitation list, `next_path` checked only before decoding, API
  tokens that can be created while a proof of the address is in progress,
  `create_instance_admin` promoting an unverified account without a flag,
  malformed invitation links sent to the API, and the `0.9.6` God Mode forms;
- the restricted-guest rule only where `0.9.6` applied it: analytics, epics,
  reactions, notifications, the activity feed, the dashboard, recents, page
  images, relations and search once more show or count work items a
  restricted guest or former member cannot view, and a work item link to a
  project the caller is not in answers 403;
- page re-parenting by any project member, cycle updates that can change a
  completed cycle, v1 cycle owners outside the project, project member roles
  outside 5, 15 and 20, a server error for a user outside the workspace,
  guest project leads who join as admins, estimates of other projects,
  deletes that take other people's sub-work items, project views edited
  through the workspace views route, project labels for removed members, and
  cross-project `duplicate_to` values;
- the Spaces short link for anyone, with the board anchor in the project list
  for non-members;
- collaboration sockets without the authorization deadline and with frames up
  to 100 MiB, and an editor that retries refused credentials;
- older assets authorized by uploader or workspace admin alone, published
  boards that list every intake item and comments on hidden work items,
  reactions stored as any text, API activity rows for refused keys, cache
  invalidation with KEYS, and image buttons that open any address;
- the `0.9.6` web app and live server: a page save refused because the page is
  locked or archived fails without notice; the forgot-password address keeps
  the email; and a stop of the live server with an editor connected waits for
  its deadline and exits with an error, while editors give up reconnecting
  after about three seconds.

Rolling back further, to `0.9.5`, works as the [`0.9.6`
notes](hangar-v0.9.6.md#known-limitations-and-rollback) describe, and it does
not undo what `0.9.6` did to accounts. Rolling back to `0.9.7-rc.1`,
`0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`,
`0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not
supported, because they are superseded.
