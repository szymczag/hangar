## Security and privacy

`0.9.1` is a security release. These notes cover everything it brings
compared with `0.9.0`.

**Restricted guests see only the sub-work items they created.** A restricted
guest is a project guest in a project whose "Guest access" setting is off. Up
to and including `0.9.0`, such a guest could list the sub-work items of any
work item in the project. Now:

- listing the sub-work items of a work item the guest did not create answers
  403, as the work item itself, its links, subscribers, comments and
  attachments already did;
- under a work item the guest created, the list holds only the sub-work items
  that guest created. Grouped lists and the per-state counts follow the same
  rule, and so does the epic's list of its work items;
- admins, members and guests in a project with "Guest access" on see what they
  saw before.

The sub-work item list of the web app's API now accepts `group_by` only for
assignees, state, state group, priority, cycle, work item type, estimate point
and creator
(`assignees__ids`, `state_id`, `state_group`, `priority`, `cycle_id`,
`type_id`, `estimate_point`, `created_by`). Any other value answers 400.

**Project search and the v1 project endpoints count only active memberships,
and show public projects only to workspace members above guest.** The web
app's project search, in the whole workspace and inside a project, and the v1
API's project list, lite list and detail now find a project when:

- the caller is an active member of it. A membership that was deactivated or
  removed no longer counts; before, search still found the project through it;
- or the project is public and the caller is an active workspace member with a
  role above guest. Workspace guests find only the projects they belong to, as
  in the web app's own project list. Before, they found every public project.

For a project the caller may not see, v1 project detail answers 404. The v1
project summary already required a workspace admin and is unchanged.

**Link previews and webhook deliveries read a bounded response in bounded
time.** When a link is added to a work item, the worker fetches the page for
its title and icon, and each webhook delivery stores the start of the
receiver's answer in the webhook log. Up to and including `0.9.0`, both read
the whole response, however large and however slowly it arrived. Now:

- a link preview reads at most 1 MiB of the page and 100 KiB of the icon, and
  a webhook delivery stores at most 10 KiB of the response body, marked
  `... [truncated]` when it is cut. Each limit counts the bytes after
  decompression;
- an icon is stored only from a 200 response whose media type is `image/*`
  (parameters are dropped, and a missing type counts as `image/x-icon`) and
  only with a complete body. Any other icon, including one larger than the
  limit, is replaced by the default icon;
- each read has a wall-clock limit, 10 s for a link preview and 30 s for a
  webhook body, and the worker bounds each whole task as well: the link
  preview at 60 s (stopped at 75 s) and a webhook delivery at 120 s (stopped
  at 150 s). A link preview that runs out of time keeps the default title and
  icon. A webhook delivery that runs out of time is logged and retried like
  any other failed delivery.

**Behaviour change: member email addresses are returned only to workspace
members above guest.** The v1 project member endpoints (`members/` and
`project-members/` under a project, their detail routes, and
`project-members-lite/`) leave out the `email` field unless the caller is an
active workspace member with a role above guest. The decision follows the
caller's workspace role, not their project role, as in the web app's
workspace member list. Every other field is unchanged. In the same endpoints:

- the member list returns active project members only. A member who was
  removed from the project no longer appears, and their detail answers 404;
- `project-members-lite/` still lists removed members with
  `is_active: false`, as before, but without `email` for a guest.

The workspace user profile (`/api/workspaces/<slug>/user-profile/<user_id>/`)
leaves out `user_data.email` when a workspace guest views another member.
Every caller still gets their own email address.

**Behaviour change: the connected-accounts API returns no provider tokens.**
The web app's `/api/users/me/accounts/`, list and detail, now returns an
explicit set of fields: `id`, `provider`, `provider_account_id`,
`last_connected_at`, `access_token_expired_at`, `refresh_token_expired_at`,
`created_at` and `updated_at`, all read-only. The provider's access, refresh and
id tokens, the provider metadata, the link to the federated identity and the
`user` field are no longer returned. This covers accounts created by the
built-in OAuth providers and by OIDC sign-in alike, which are stored the same
way. A field added to accounts later is not returned until it is added to that
set. The web app reads only `provider` and `provider_account_id` and needs no
change.

**Workspace estimates follow the caller's role and memberships.** The
workspace estimates list, which the web app loads for the whole workspace, now
returns:

- for a workspace admin, the estimates of every project;
- for a workspace member, those of the projects they are an active member of
  and of public projects;
- for a workspace guest, only those of the projects they are an active member
  of.

Before, every workspace member, guests included, got the estimates of every
project in the workspace. The list is no longer cached, so a change to a
membership, a role or an estimate shows on the next request; before, a cached
list could be served for up to two hours.

**Editor images reach the legacy asset endpoints only through a plain key.**
When an editor image is removed or restored, the web app and the published
boards read an asset key from the image's source. A source that is an asset id
is used only when it is a UUID. A legacy `http` or `https` source gives a key
only when its last path segment is a single plain segment: the query string
and fragment are never part of it, and a source whose path holds a backslash,
a tab or line break, a `.` or `..` segment (plain or percent-encoded), or an
encoded `/` or `\` gives no key. Without a key, no request is sent. Every
client method that puts an asset id into an API path, for upload status,
deletion, restoring and the existence check, now checks for a UUID itself and
sends nothing otherwise.

**Sign-in no longer fails when the browser sends no User-Agent or the identity
provider sends no avatar or name.** Up to and including `0.9.1-rc.1`, three
kinds of valid sign-in failed with a 500, and the database wrote the account's
row, as it failed to store it, to its log: a sign-in without a `User-Agent`
header, an OIDC or SAML sign-in whose provider sent no name or avatar, and a
sign-in with attribute sync on whose provider sent no avatar. OAuth and Google
sign-up already stored missing names and avatars as empty. Now:

- the `User-Agent` recorded at sign-in and in the session's device details is
  trimmed, cut to 512 characters, and stored as empty when the header is
  missing. This covers sign-in to the web app and the published boards, God
  Mode sign-in with a password or a security key, and the first
  administrator's sign-up;
- an avatar or name that an OAuth, OIDC, SAML or Google sign-in leaves out is
  stored as empty;
- such a sign-in succeeds, and no account row reaches the database log from
  it. A request that sends the header records it as before, trimmed and cut
  to 512 characters.

The dependencies with published advisories are raised:

- `ws` to 8.23.0 and 7.5.14 (CVE-2026-140009, GHSA-37g9-w4hg-h9qr), which
  the `live` server's collaboration socket uses and the `space` image also
  ships;
- `dompurify` to 3.5.0 (CVE-2026-144292, GHSA-hrxw-jjj6-2g2j; and
  CVE-2026-140391, GHSA-qm7q-q8h9-jg8q), the sanitizer behind the
  Trusted Types policy and the editor in the `web`, `space`, `admin` and
  `live` images;
- `github.com/klauspost/compress` to v1.20.2 in the bundled Caddy of the
  `proxy` and all-in-one images (CVE-2026-116591, GHSA-fpmh-frq8-7rj8). Caddy
  itself stays 2.11.7;
- Django to 5.2.20 in the `api` image (CVE-2026-132092, CVE-2026-124827,
  CVE-2026-115868, CVE-2026-125673, CVE-2026-119642, CVE-2026-127929,
  CVE-2026-132809, CVE-2026-111211 and CVE-2026-111362).

These clear the findings that the image scan reported for the `0.9.0` images.

## Migrations and compatibility

**Behaviour change: the v1 work item API applies `state`, `parent` and
`type`.** Up to and including `0.9.0`, the v1 API (`/api/v1/`) took only
`state_id`, `parent_id` and `type_id` when a work item was created or
updated. A request that sent `state`, `parent` or `type`, as upstream Plane's
clients do, was answered with success and the field was left unchanged. Now:

- `state`, `parent` and `type` are accepted as other names for `state_id`,
  `parent_id` and `type_id`, with the same checks. A malformed value is a 400.
  `state: null` and `parent: null` clear the field; `type: null` is refused,
  as `type_id: null` is;
- a request that sends both names of a field with different values is a 400
  naming the field;
- activity and webhook payloads record the change under `state_id`,
  `parent_id` or `type_id`, including an intake work item's update;
- responses keep their shape.

A v1 create without a type now gets the project's default work item type
before it is checked, as the web app already did. In a project whose default
type is the Epic type, such a create with a parent is refused with a 400; in a
project whose default type is Workshop, it must meet the workshop rules, for
example an active trainer as assignee.

**Upgrade notes.** Read these before you upgrade from `0.9.0`:

1. **API clients see these changes.** In the public v1 API (`/api/v1/`,
   used with API keys):
   - a workspace guest's API key no longer gets `email` from the project
     member endpoints. Clients that read the field must treat it as optional;
   - removed project members no longer appear in the project member list, and
     their member detail answers 404, for every caller;
   - a workspace guest's API key no longer lists public projects the guest
     does not belong to, and their detail answers 404;
   - an API key whose project membership was deactivated or removed no
     longer lists that project, and its detail answers 404;
   - `state`, `parent` and `type` in a work item create or update now take
     effect, as the item above describes. A client that sent them expecting
     no change, or sent both names with different values, must be corrected,
     and a create without a type follows the project's default type.

   In the web app's own API (`/api/`, used with a session), which the web app
   already handles:
   - a workspace guest no longer gets other members' email from the workspace
     user profile;
   - `/api/users/me/accounts/` no longer returns tokens, provider metadata,
     the identity link or `user`;
   - project search and the workspace estimates list follow the caller's
     active memberships and workspace role, as the items above describe;
   - the sub-work item list answers 400 for a `group_by` outside the list
     above. The web app sends no `group_by` there.

2. **The `api` image runs Django 5.2.20** instead of 5.2.17. No setting
   changes. The cached time zone list is rebuilt once after the upgrade.
3. **The `proxy` image is rebuilt** with the raised `compress` module, and the
   all-in-one image carries the same Caddy binary. Its configuration and
   behaviour do not change.
4. **No new background task.** This release adds no Celery task and changes
   no task's arguments, so the workers need not be stopped before the API. The
   link preview and webhook delivery tasks gain time limits, which the worker
   that runs a task applies; a `0.9.0` worker still runs a message from this
   release's API, without those limits, and the reverse.

**No migration.** This release adds no database or license migration compared
with `0.9.0`, and the migrations lockfile is unchanged. The Helm chart does not
change: its templates, values, schema and Secrets are those of `0.9.0`. The
Compose and Swarm deployment contract does not change either: the services,
settings and `variables.env` keys are those of `0.9.0`. The Compose file
changes as it does in every release: its header names `v0.9.1`, and it
pins the Hangar images to this release's digests. Each release builds all
seven Hangar images (`web`, `admin`, `space`, `live`, `api`, `proxy` and the
all-in-one `aio`) afresh, with the release's version and refreshed Alpine
packages, so every image digest changes. Of the application code, compared
with `0.9.0`:

- `api` carries the sub-work item, search, project, estimate, member email and
  account rules, the link preview and webhook response limits, the v1 work
  item field names, the sign-in metadata defaults, and Django 5.2.20 (the
  Celery workers, the scheduler and the migrator run the `api` image);
- `web` carries the asset key rules and `dompurify` 3.5.0;
- `space` carries the asset key rules, `dompurify` 3.5.0 and `ws` 8.23.0;
- `admin` carries `dompurify` 3.5.0;
- `live` carries `ws` 8.23.0 and 7.5.14 and `dompurify` 3.5.0;
- `proxy` carries the rebuilt Caddy;
- the all-in-one image bundles them all.

`setup.sh` and `swarm.sh` are unchanged since `0.9.0`, apart from the release
each names (`SCRIPT_RELEASE`), which the release workflow writes into them.
The in-app release notes in the web app name this release.

Before you upgrade, check any client that uses the v1 API with a guest's API
key, reads removed project members or sends `state`, `parent` or `type` to
the v1 work item API, and any script that calls the web app's
API for connected accounts, the user profile or sub-work items, against the
first upgrade note.

Upgrade from `0.9.0`. The installers pick `0.9.1` on their own as the latest
stable release, but the `0.9.0` script refuses a newer release than its own,
so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.1`, verifies it and changes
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
   `0.9.1`, the latest stable release.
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

Use the `v0.9.1` all-in-one image, which the `stable` tag now also points to, or
on Kubernetes run `helm upgrade` with `--version 0.9.1`; the values need no
change and the workers need not be stopped first. Reload open web app and Spaces
tabs after the upgrade. Upgrading from a release older than `0.9.0`, including
`0.9.0-rc.1` and `0.9.0-rc.2`, also brings what the [`0.9.0`
notes](hangar-v0.9.0.md) and the releases before it describe; read them first.
In particular, an upgrade from `0.8.0` or earlier stops the workers before the
API, as upgrade note 1 there describes.

**If you run `0.9.1-rc.1`.** `0.9.1` is built from the `0.9.1-rc.1` source plus
the sign-in fix described under Security and privacy, its release notes and
version. Only the `api` code changes since `0.9.1-rc.1`, in the `api` image and
the all-in-one image that bundles it; the chart, the deployment contract and the
other images' code are unchanged, and there is no migration. The candidate's
script also refuses `0.9.1` as a newer release, so on Compose and Swarm run
`./setup.sh update-script`, back up, run `./setup.sh upgrade`, then on Compose
`./setup.sh start`. The workers need not be stopped first. Use the `v0.9.1`
all-in-one image, or on Kubernetes run `helm upgrade` with `--version 0.9.1`;
the values need no change.

Product version is `v0.9.1`, Git tag `hangar-v0.9.1`, Helm chart version
`0.9.1`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.1`.

## Known limitations and rollback

`0.9.1-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.1`. The
previous stable release, for upgrades and rollback, is `0.9.0`. The release
pipeline qualifies the Compose upgrade from `0.9.0` before it publishes this
release: `0.9.0` is installed from its release assets, filled with data,
backed up, upgraded with this release's script, and the backup is restored into
a fresh installation.

The known limitations of `0.9.0`, which its
[release notes](hangar-v0.9.0.md#known-limitations-and-rollback) list, still
apply. In addition:

- The v1 API's `expand=` still returns the `email` of expanded users, such as
  `assignees` and `created_by`, to every caller, guests included.
- On a work item a restricted guest created, each of its sub-work items still
  reports in `sub_issues_count` how many sub-work items it has, including ones
  the guest did not create and cannot list.
- The editor sends no delete or restore request for an image whose legacy
  source gives no key under the rules above, so such an image's stored file is
  neither removed nor restored with it. The server does not yet check image
  sources when content is saved.
- On Kubernetes this release is qualified for evaluation on AMD64 only: the
  production profile has still not completed qualification, so do not run the
  chart in production yet.

**Rolling back to `0.9.0`** needs no schema change and no change to the Helm
values: only the images change. An all-in-one installation that follows the
`stable` tag has to name `v0.9.0` to roll back, because `stable` now points to
`0.9.1`. This release adds no background task, so the queue need not be
drained first. Everything created on this release stays
readable there. On Compose run `HANGAR_RELEASE=v0.9.0 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.0 ./swarm.sh
upgrade`; use the `v0.9.0` all-in-one image, or on Kubernetes run
`helm upgrade` with `--version 0.9.0`. The release check in this release's
script never refuses an older release, so it does not stand in the way of a
rollback.

Rolling back brings back sub-work items that restricted guests can list under
any work item, any `group_by` on that list, project search and the v1 project
endpoints that count deactivated and removed memberships, public projects
listed to workspace guests in search and the v1 API, every project's estimates
for every workspace member, the cached estimates list, link previews and
webhook deliveries that read whole responses without a time limit, link-preview
icons stored from any response, v1 work item `state`, `parent` and `type`
accepted and ignored, v1 creates checked without the project's default type,
member email addresses for guests' API keys and in
the workspace user profile, removed members in the v1 project member list,
provider tokens and metadata in the connected-accounts API, the earlier asset
key rules in the editor, sign-in that fails without a `User-Agent` header or
a provider's avatar or name, and `ws` 8.21.0 and 7.5.11, `dompurify` 3.4.17,
`compress` v1.20.1 and Django 5.2.17 with the advisories above. Rolling back to
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
