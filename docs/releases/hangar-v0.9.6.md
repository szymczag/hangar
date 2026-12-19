## Security and privacy

`0.9.6` is a security and maintenance release. These notes cover everything
it brings compared with `0.9.5`: rules for who can accept an invitation,
publish a project and lock a page, two fixes to how the web app keeps an open
workspace on screen, and updated dependency pins. Its second release
candidate, `0.9.6-rc.2`, had the same code; only the in-app release notes and
the known limitations below are new.

**Accepting an invitation needs proof of the email address.** An invitation
is claimed by its invitee, and the claim now needs proof that the invitee
controls the invited address: either a verified email on the account, or the
token from the invitation email. This follows upstream Plane 1.5.1
(0a6fb5ecb3) and 1.5.3-rc1 (10a3dfeda0). Now:

- the invitations list (`GET /api/users/me/workspaces/invitations/`) and
  bulk accept, which the web app uses on the invitations screen and during
  onboarding, work only for an account with a verified email. For any other
  account the list is empty and accept answers 403. The list no longer
  returns the invitation token or the invite link;
- accepting through the link in the invitation email needs the token and an
  account with the invited address, as before. It does not mark the account's
  email as verified;
- invitations already accepted are applied at sign-in only for a verified
  email;
- a project invitation is accepted only with the token from its email, as
  before, and the self-service project invitation list stays refused;
- with sign-up disabled (`ENABLE_SIGNUP=0`), only an invitee can sign up. A
  password sign-up must now carry the token of an active invitation for the
  address, which the invite link brings to the form; a sign-up with an email
  code or an identity provider proves the address itself. One invitation
  authorizes one sign-up, and an expired or already accepted invitation
  authorizes none;
- the invitation token is compared in constant time, as the last paragraph
  of the next item describes;
- the web app keeps the invite link, its query string included, through the
  sign-in redirect, the sign-in and sign-up screens, the identity-provider
  start and a sign-in with an email code, so the link still works after the
  invitee signs in or signs up.

An email address is verified where the account shows control of the mailbox:
an account created with an email code or an identity provider; a sign-in with
an email code, GitHub, GitLab or Gitea; a Google, OIDC or SAML sign-in whose
asserted address equals the account's; a completed password reset; and a
confirmed email change. Until now a confirmed email change cleared the flag.
A password sign-in or password sign-up never verifies the address. See
[Claiming an invitation](../authorization-model.md#claiming-an-invitation).
The first upgrade note says which accounts this affects.

**The first proof of an email address ends earlier access to the account.**
Anyone can sign up with a password on an address they do not own, so until
the address is proven, the password, sessions and API tokens of that account
may belong to someone else. The first time an account's email address is
proven, the access that existed before that proof ends. This follows upstream
Plane 1.5.3-rc1 (7fe3e20e00). Now:

- a first proof is a sign-in with an email code; a GitHub, GitLab or Gitea
  sign-in of an existing account; a Google, OIDC or SAML sign-in whose
  verified email equals the account's; or a completed password reset, in the
  web app or on published boards;
- the first proof ends every session of the account and deactivates every
  personal API token it has. The token list shows a deactivated token as
  inactive. The session of the sign-in that proved the address is created
  afterwards and stays;
- a sign-in proof replaces the password with an unusable random one, and the
  user sets a new password from the profile security settings. A reset keeps
  the password the user has just chosen;
- the password change, the cleanup and the verified mark happen together. If
  the cleanup fails, the account stays unverified and the next proof runs it
  again. A profile update that started before the proof cannot undo it;
- later proofs and password sign-ins change nothing, and instance
  administrators are exempt: the administrator created at setup signs in with
  the password chosen there;
- because administrators are exempt, promoting an account to instance
  administrator through the API (`POST /api/instances/admins/`) refuses an
  account whose email address is not verified (400). The admin web app has no
  screen that calls this endpoint.

A confirmed email change now ends every session of the account, not only the
current one. It does not change the password or the API tokens.

Presented secrets are compared in constant time as bytes: invitation tokens
at closed sign-up and at the invitation link, the OAuth state of every
provider, and the SAML sign-in cookie. A value that is not ASCII, or that the
encoding cannot represent, is refused like any wrong value instead of causing
a server error, and an empty value never matches.

**Project publishing and page locking are limited to the roles that own
them.** Each rule follows upstream Plane: 1.5.1 (df04d09750, 514288c26c) and
1.5.3-rc1 (9ce8ad23ba). Now:

- publishing a project, changing its publish settings and unpublishing it
  need the project admin role; a workspace admin who is a member of the
  project counts as one. Other project members can still read the publish
  settings and get 403 for the rest. The web app already offered publishing
  only to project admins;
- a page's lock state and archive date change only through the lock and
  archive actions. Creating or updating a page ignores `is_locked`,
  `archived_at` and the audit fields (`created_by`, `updated_by`,
  `created_at` and `updated_at`), so an update can no longer lock, unlock,
  archive or restore a page;
- locking a page, like archiving it, is an action of the page's owner or a
  project admin; any other project member gets 400. Unlocking and restoring
  were already limited to them.

**After a limit close, coming back online no longer reconnects the page.**
This resolves the `0.9.5` known limitation of the same name. In `0.9.5`, when
the network came back, the web app reloaded the workspace's member
information and showed a loading spinner in place of the open screen while it
did. That reopened the page: after the live server had closed it as too large
(`document_too_large`) or nested too deeply (`document_too_deep`), the browser
connected to the live server again, the live server stored the page again,
the API refused it once and the live server closed it again, and the limit
banner was hidden for about ten seconds in between. Now:

- the member information is reloaded behind the open screen, which stays as
  it was. The spinner shows only while a workspace's member information loads
  for the first time;
- after a limit close, nothing reconnects the page to the live server until
  it is reloaded or another page is opened, and the limit banner stays;
- a Ctrl+S (Cmd+S on macOS) save after a limit close, and the autosave it
  resumes, are no longer reset when the network comes back;
- any other close by the server, such as a lost connection, an administrator's
  close or a restart, reconnects on focus and when the network comes back, as
  before.

**A user removed from a workspace sees its no-access screen.** When the
member information of a workspace is reloaded, for example when the network
comes back, and the API answers that the user is no longer a member (an empty
membership, or a 403 or 404), the web app forgets the user's role and project
roles in that workspace and shows "Not Authorized!" in place of the open
screen. Other workspaces are untouched. In `0.9.5` the workspace stayed on
screen, with the user's project roles, until the page was reloaded. The API
refused the removed user's requests throughout, in `0.9.5` too; only the
display was wrong. Now:

- a refused request is not retried, so the no-access screen stays;
- a request that only fails (no response, a 5xx, 408 or 429) keeps what is
  shown and is retried as before;
- a draft count that arrives after the membership is gone no longer brings
  the workspace back on screen.

**picomatch and postcss are pinned per release line, and postcss moves to
8.5.35.** Every copy of picomatch 2 stays at 2.3.2, and every copy of
picomatch 4 is pinned to 4.0.7; both are at or above the releases that fix
GHSA-c2c7-rcm5-vvqj and GHSA-3v7f-55p6-f55p. postcss moves from 8.5.25 to
8.5.35, and all its users share that one copy. Every user of picomatch or
postcss now gets a version inside the range it declares. No advisory affects
`0.9.5`'s copies of either. postcss reaches the published images through
sanitize-html; picomatch reaches the `live` image, and so the all-in-one
image, only through a file-watcher library that `live` never starts. The
other copies are used only while building. The production dependency audit
in CI now runs without any exception.

No other security or privacy behaviour changes.

## Migrations and compatibility

**Upgrade notes.** Read these before you upgrade:

1. **Accepting a workspace invitation from the invitations list or during
   onboarding now requires a verified email address.** Three groups of accounts
   are not verified: accounts created with a password, accounts whose email
   address was changed before this release (the old code cleared the flag on
   every change), and the instance administrator created at setup. If such an
   account has pending invitations, the user can accept them with the link in
   the invitation email, or verify the address first by signing in with an
   email code or resetting the password. After that the invitations appear as
   before. Verifying is the first proof that the second upgrade note describes:
   except for instance administrators, it deactivates the account's personal
   API tokens and, after a sign-in, replaces its password. Accounts created
   with an email code, Google, GitHub, GitLab, Gitea, OIDC or SAML are already
   verified. On an instance with sign-up disabled, a password sign-up now has
   to come from the invitation link. No data migration runs, and no existing
   account is marked verified.
2. **The first proof of an email address ends earlier access to the
   account.** The first time an account proves its email address, by
   signing in with an email code, with GitHub, GitLab, Gitea, Google, OIDC or
   SAML, or by resetting the password, its other sessions are signed out and
   its personal API tokens are deactivated. After a sign-in (not a reset),
   the old password stops working, and the user sets a new one from the
   profile security settings. Users who relied on their password have to set
   or reset it after their first email-code or provider sign-in. This
   happens once per account, and only to accounts whose address was not yet
   verified: mostly accounts created with a password and accounts whose
   address was changed before this release. Instance administrators are
   exempt.

   **Personal API tokens used by integrations or CI stop working without
   warning** the first time their owner proves the address, if that owner's
   address was not yet verified. Nothing is sent beforehand; the integration
   simply starts getting 403. Before you upgrade, find the accounts with
   unverified addresses that own tokens in use and rotate those tokens on
   purpose: have the owner prove the address first, then create the new
   token. A user whose tokens were deactivated this way has to create new
   ones.

   An account can be promoted to instance administrator through
   `POST /api/instances/admins/` only once its email address is verified. A
   confirmed email change now signs out every session of the account.

3. **Only project admins publish a project, and page updates no longer set the
   lock state or the archive date.** A project member who is not an admin can
   no longer publish a project, change its publish settings or unpublish it,
   and an integration that does so through the API as such a member gets 403.
   Creating or updating a page now ignores `is_locked`, `archived_at` and the
   audit fields instead of storing them; an integration that set them that way
   has to call the lock and archive actions, which only the page's owner or a
   project admin may do. The web app needs no change: it already offered these
   actions to those roles only.
4. **The invitations list no longer returns the invitation token or the
   invite link.** An integration that read them from
   `GET /api/users/me/workspaces/invitations/` has to take the link from the
   invitation email instead.

No migration. This release adds no database or license migration compared
with `0.9.5`, and the migrations lockfile is unchanged, so the upgrade needs
no downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.5`.

No setting changes. The upgrade adds nothing to `plane.env`, and the Compose
and Swarm deployment contract is that of `0.9.5`: the services,
`variables.env` and the installers' questions are unchanged. `ENABLE_SIGNUP`
keeps its meaning; with it off, a password sign-up now also needs the
invitation token, as the first upgrade note says. The Compose file changes as
it does in every release: its header names `v0.9.6`, and it pins the
Hangar images to this release's digests. The Helm chart's templates, schema,
values and Secrets are those of `0.9.5`; only its version, its image digests
and its README change, so the values need no change and the ConfigMaps stay
the same. The chart README and the Kubernetes guide now say, for logs that
earlier releases wrote, to restrict who can read them.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.5`:

- `api` carries the invitation, email verification, sign-up, account,
  project publishing and page rules above (the Celery workers, the scheduler
  and the migrator run the `api` image). The password reset of published
  boards is served by `api` and verifies the address too;
- `web` carries the two fixes to the open screen above and keeps the invite
  link through sign-in and sign-up. The in-app release notes name this
  release;
- `web`, `space` and `live` ship postcss 8.5.35 through sanitize-html, which
  cleans HTML there;
- Vite builds the `web`, `admin` and `space` front ends with postcss 8.5.35
  and picomatch 4.0.7;
- `live` also carries picomatch 4.0.7, for a file-watcher library it never
  starts;
- the `proxy` code is unchanged;
- the all-in-one image bundles all of these.

Upgrade from `0.9.5`, after reading the upgrade notes above. The installers
pick `0.9.6` on their own as the latest stable release, but the `0.9.5`
script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.6`, verifies it and changes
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
   `0.9.6`, the latest stable release.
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

Use the `v0.9.6` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.6`; the values need no
change, and the workers need not be stopped first. Upgrading from a release
older than `0.9.5`, including `0.9.5-rc.1`, also brings what the
[`0.9.5` notes](hangar-v0.9.5.md) and the releases before it describe; read
them first. In particular, an upgrade from `0.9.3` or earlier must check
every rate setting against the first upgrade note of `0.9.4`, and an upgrade
from `0.8.0` or earlier stops the workers before the API, as the
[`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.6-rc.2`, nothing changes but the version: `0.9.6` is built
from the `0.9.6-rc.2` source with its own release notes, and no application
code, chart, value or setting changes since that candidate. If you run
`0.9.6-rc.1`, the upgrade also brings the invitation, account, project
publishing and page rules above, which that candidate does not have, and the
invite link kept through sign-in and sign-up; read the upgrade notes above
first. From either candidate, upgrade by the stable path above, because the
candidate's script refuses `0.9.6` as a newer release: on Compose and Swarm
run `./setup.sh update-script` first, back up, run `./setup.sh upgrade`, then
on Compose `./setup.sh start`. Use the `v0.9.6` all-in-one image, or on
Kubernetes run `helm upgrade` with `--version 0.9.6`; only the images and the
version change, and the values need no change.

Product version is `v0.9.6`, Git tag `hangar-v0.9.6`, Helm chart version
`0.9.6`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.6`.

## Known limitations and rollback

`0.9.6-rc.1` and `0.9.6-rc.2` were the release candidates for this release
and are superseded by it; do not install them, and upgrade an installation on
either of them to `0.9.6`. `0.9.6-rc.1` does not have the invitation,
account, project publishing and page rules above.

A Compose upgrade test of a populated installation from `0.9.5` to
`0.9.6-rc.1` passed, and so did one from `0.9.6-rc.1` to `0.9.6-rc.2`. In the
second, every image matched the release, no migration ran, `plane.env` changed only in its
release version, and the services came up healthy without restarts. On
`0.9.6-rc.2`, a project member who is not an admin could not publish, change
or unpublish a project, page updates no longer set the lock state or the
archive date, and only the page's owner or a project admin could lock it. An
account with an unverified address saw no invitations and could not bulk
accept them, joined with the invitation token without being marked verified,
and saw its invitations, without the token, once an email-code sign-in had
verified it. With sign-up disabled, a password sign-up was refused without the
invitation token and admitted with the invite link. The first proof of the
address ended the earlier session, refused the old password and the
deactivated personal API token (403), and kept the session of the sign-in
that proved it; a password reset did the same and kept the new password. The
test found no new limitation.

The previous stable release, for upgrades and rollback, is `0.9.5`. The
release pipeline qualifies the Compose upgrade from `0.9.5` before it
publishes this release: `0.9.5` is installed from its release assets, filled
with data, backed up, upgraded with this release's script, and the backup is
restored into a fresh installation.

The known limitations of `0.9.5`, which its
[release notes](hangar-v0.9.5.md#known-limitations-and-rollback) list, still
apply, with this exception:

- after a limit close, coming back online no longer reconnects the page to
  the live server, so the page is not closed again and the limit banner is not
  hidden. That limitation is fixed.

What remains:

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

**Rolling back to `0.9.5`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.5 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.5 ./swarm.sh
upgrade`; use the `v0.9.5` all-in-one image (an installation that follows
the `stable` tag has to name `v0.9.5`, because `stable` now points to
`0.9.6`); on Kubernetes run `helm upgrade` with `--version 0.9.5`. The release
check in this release's script never refuses an older release, so it does not
stand in the way of a rollback. Everything created on this release stays
readable there.

A rollback does not undo what this release did to accounts. Email addresses it
marked as verified stay verified, which `0.9.5` ignores for invitations.
Personal API tokens it deactivated stay inactive, passwords it replaced stay
replaced, and sessions it ended stay ended. Users still have to reset their
password or create new tokens, and a rollback does not restore an integration
that stopped at its owner's first proof.

Rolling back brings back:

- the invitations list, bulk accept and the invitations applied at sign-in
  without proof of the email address, an invitations list that returns the
  invitation token and the invite link, and, with sign-up disabled, password
  sign-ups admitted by any active invitation for the address without its
  token;
- an email change that clears the verified flag, and no verification of the
  address when an existing account signs in with an email code or an
  identity provider, or completes a password reset;
- publishing, changing and unpublishing a project by any project member,
  page create and update that store `is_locked` and `archived_at`, and
  locking a page by any project member;
- password, sessions and API tokens that survive the first proof of the
  address, an email change that ends only the current session, promotion of
  an unverified account to instance administrator, and secret comparisons
  that answer a server error to some malformed values;
- the `0.9.5` web app: when the network comes back, the open screen is
  replaced by a spinner and opened again, which after a limit close
  reconnects the page, closes it again and hides the limit banner for about
  ten seconds; a user removed from a workspace keeps seeing it, with their
  project roles, until the page is reloaded, while the API refuses their
  requests; and an invite link that can lose its query string through
  sign-in;
- postcss 8.5.25 and picomatch 2.3.2 for every user of picomatch, which no
  advisory affects.

Rolling back further, to `0.9.4`, works as the
[`0.9.5` notes](hangar-v0.9.5.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.6-rc.2`, `0.9.6-rc.1`, `0.9.5-rc.1`, `0.9.4-rc.2`,
`0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`, `0.9.1-rc.1`, `0.9.0-rc.1` or
`0.9.0-rc.2` is not supported, because they are superseded.
