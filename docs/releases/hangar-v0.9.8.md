## Security and privacy

`0.9.8` is a maintenance release that brings Hangar to Plane 1.5.2. These
notes cover everything it brings compared with `0.9.7`: GitHub, GitLab and
Gitea sign-in that follows the provider's God Mode switch, points estimates
that accept only numbers, the Plane 1.5.1 and 1.5.2 fixes to the API, the
phone layout, work items, the editor and the translations, and two upstream
advisories confirmed as already handled. Its release candidate, `0.9.8-rc.1`,
had the same code; only the in-app release notes and the stack test summary
under known limitations are new.

**GitHub, GitLab and Gitea sign-in follows the God Mode switch.** A sign-in
provider now accepts sign-ins only while its switch under **Authentication**
in God Mode is on. Google, OIDC and SAML already worked this way; GitHub,
GitLab and Gitea checked only that a client id and secret were stored, so a
provider switched off with its credentials left in place still signed users
in through its start URL. This follows upstream Plane 8fc1cbc550 (WEB-10168),
a low-severity fix. Now:

- with the switch off, the provider's start URL and its callback, in the web
  app and on published boards, redirect with the provider's "not configured"
  error, including a callback for a sign-in that began before the switch was
  turned off;
- switching a provider off stops new sign-ins at once and keeps its
  credentials stored for later. Existing sessions are not ended;
- the sign-in screens already hid a switched-off provider, so only links that
  call its start URL directly change.

The first upgrade note says which installations this affects and how to check
before upgrading. See
[The provider switch decides sign-in](../federated-sso-security.md#the-provider-switch-decides-sign-in).

Two upstream advisories published for Plane 1.5.1 and 1.5.2 were checked
against Hangar, and tests now pin both rules: GHSA-rjjj-39cp-p75r (images of a
draft work item readable by other members) does not affect Hangar, which
serves an image of a draft only to the draft's creator; and
GHSA-hv5g-8mxm-8262 (restricted guests reading images of pages they cannot
open) was fixed in `0.9.7`, and images of private pages were always refused.
Every commit of Plane 1.5.1 and 1.5.2 is assessed in the
[upstream assessment](https://github.com/szymczag/hangar/issues/408#issuecomment-7906028230).

**Points estimates accept only numbers.** A value in a points estimate must
be a plain non-negative decimal number. Writing any other value, such as
`M = 2`, `-1` or `1e3`, gets 400. Categories estimates still accept text.
Values already stored are not changed: a value that is not a number counts as
no estimate (0) in burndown and in cycle, module and analytics totals, where
it made the request fail before. This follows upstream Plane b84d6c08fe.

**The web app fits phone screens better.** These follow the Plane 1.5.2
phone fixes (290383d7f9, 184c71e4ca, 5312eeb1f7, ded6c868ab, c639013039,
5fda60cc16, 0576587bc9, f5feb46696 and 3c483be2db). On a phone:

- the sidebar opens above the tab bar and closes after a project is opened;
- the project tab bar keeps its overflow menu reachable;
- list loaders stay within the screen, and nested sub-work item lists scroll
  sideways;
- the Analytics button sits in the centre of the header, and the view header
  shows the layout choice and a compact Add work item button;
- the settings menu closes once a page is chosen, and the end of a settings
  page is no longer hidden behind the menu bar;
- the calendar's day list is shown once instead of twice.

**Expanded sub-work items stay open after a refresh.** In the list layout,
the rows whose sub-work items are open are remembered in the browser, per user
and workspace, for up to 100 rows, so a refresh keeps them open. People who
share a browser do not see each other's rows. A list that upstream Plane keeps
under one shared browser key for everyone is never read, and it is removed
once. This follows upstream Plane f7f0143bf0.

**Work item, editor and API fixes from upstream 1.5.1 and 1.5.2.** Now:

- attachment lists show the stored name as uploaded, and the attachment card
  takes the file type from the name (f48afc2eb2);
- a click inside the create or edit dialog no longer reaches the page behind
  it (3c4206f3a4);
- a click on a link in the editor opens it only in a new tab, and the page
  itself no longer follows the link as well (c72e9d48a7);
- a v1 API intake item whose name is longer than 255 characters gets 400
  instead of a server error, and nothing is written (c521f5df8a);
- a recent visit is recorded in one write, so two visits at once no longer
  fail (18b567f7e8);
- the webhook task no longer prints to the console when debugging is on
  (d375721c24), and the web app no longer logs three leftover debug messages
  (d6f3195040);
- the root `.dockerignore` keeps `.env` files, virtual environments and
  compiled Python files out of the front-end image builds at any depth
  (ff63c58dea).

**Translations from Plane 1.5.1 and 1.5.2.** Rich filter labels, filter
operators and the command palette's search placeholder are translated in all
19 locales, settings headings and "Completed on" are translated where Hangar
still showed English, the sticky note's brand mark is corrected in four
locales, and GitLab is spelled the same everywhere (5bd6245318,
da21a8ff8b, 67f7e174e9, 5ecdaa0def and 312d32ba6e).

No other security or privacy behaviour changes.

## Migrations and compatibility

**Upgrade notes.** Read these before you upgrade:

1. **GitHub, GitLab or Gitea sign-in stops if the provider was never
   switched on in God Mode.** An instance that has a provider's credentials
   stored but never switched that provider on in God Mode stops accepting its
   sign-ins after the upgrade, until an administrator switches it on under
   **Authentication**. The sign-in screens already hid such a provider, so
   only links that call its start URL directly were still working. Before
   upgrading, open God Mode → **Authentication** and check each provider your
   users sign in with. A provider shown as off with credentials filled in is
   affected: switch it on there, before or right after the upgrade.

   With the default `SKIP_ENV_VAR=1`, the switch is read from the database.
   An `IS_GITHUB_ENABLED`, `IS_GITLAB_ENABLED` or `IS_GITEA_ENABLED`
   environment variable is copied into the database only when the key does
   not exist yet, at the first start of a new instance. On an existing
   instance, setting it now has no effect: switch the provider on in God Mode
   instead. The environment variable is read directly only with
   `SKIP_ENV_VAR=0`. Existing sessions are not ended.

2. **Points estimates refuse values that are not numbers.** Integrations that
   write points estimate values must send plain non-negative decimal numbers;
   anything else gets 400. Values already stored are kept and count as 0 in
   burndown and totals. A bulk update of a points estimate that still holds
   such a value is refused until every value of the estimate is a number.
3. **A v1 API intake item with a name over 255 characters gets 400.** Before,
   the request failed with a server error. Nothing is written either way.
4. **Expanded sub-work item rows are remembered per user.** After the upgrade,
   the list layout keeps open rows across a refresh, per user and workspace.
   Earlier releases did not keep expanded rows.
5. **The phone layout changes.** The sidebar, tab bar, headers, settings menu
   and calendar day list behave as the first section describes. Screenshots
   or instructions for phone users may need an update.

The upstream base is now recorded as Plane 1.5.2, by assessment: the fixes of
Plane 1.5.1 and 1.5.2 were absorbed area by area, in `0.9.6`, `0.9.7` and this
release, and every commit is assessed in the
[upstream assessment](https://github.com/szymczag/hangar/issues/408#issuecomment-7906028230).
The in-app build dialog says "Built on Plane 1.5.2". The upstream revision is
unchanged.

No migration. This release adds no database or license migration compared
with `0.9.7`, and the migrations lockfile is unchanged, so the upgrade needs
no downtime for the schema. It adds no background task and changes no task's
arguments, so the workers need not be stopped before the API, and the queue
need not be drained before a rollback to `0.9.7`.

No setting changes. The upgrade adds nothing to `plane.env`, and the Compose
and Swarm deployment contract is that of `0.9.7`: the services,
`variables.env` and the installers' questions are unchanged. The Compose file
changes as it does in every release: its header names `v0.9.8`, and it
pins the Hangar images to this release's digests. The Helm chart's templates,
schema, values and Secrets are those of `0.9.7`; only its version, its image
digests and its README change, so the values need no change and the
ConfigMaps stay the same.

Each release builds all seven Hangar images (`web`, `admin`, `space`, `live`,
`api`, `proxy` and the all-in-one `aio`) afresh, with the release's version
and refreshed Alpine packages, so every image digest changes. Of the
application code, compared with `0.9.7`:

- `api` carries the provider switch, the points estimate rule, the intake
  name limit, the recent visit write and the webhook change (the Celery
  workers, the scheduler and the migrator run the `api` image);
- `web` carries the phone layout, the expanded rows, the attachment, dialog
  and editor link fixes, and the translations. The in-app release notes name
  this release;
- `space` and `admin` carry the translations, and `space` the editor link
  fix;
- `live` is rebuilt with the shared editor package, whose only change acts in
  the browser, and the `proxy` code is unchanged;
- the all-in-one image bundles all of these.

Upgrade from `0.9.7`, after reading the upgrade notes above. The installers
pick `0.9.8` on their own as the latest stable release, but the `0.9.7`
script refuses a newer release than its own, so on Compose and Swarm:

1. Let the script replace itself: `./setup.sh update-script`. It downloads the
   script of the latest stable release, `0.9.8`, verifies it and changes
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
   `0.9.8`, the latest stable release.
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

Use the `v0.9.8` all-in-one image, which the `stable` tag now also points to,
or on Kubernetes run `helm upgrade` with `--version 0.9.8`; the values need no
change, and the workers need not be stopped first. Upgrading from a release
older than `0.9.7`, including `0.9.7-rc.1`, also brings what the [`0.9.7`
notes](hangar-v0.9.7.md) and the releases before it describe; read them first.
In particular, `0.9.7` signs
each administrator out of God Mode once and its chart checks
`live.shutdownTimeoutSeconds` against the termination grace period, the
first proof of an account's email address that `0.9.6` introduced ends the
account's earlier sessions and personal API tokens, an upgrade from `0.9.3`
or earlier must check every rate setting against the first upgrade note of
`0.9.4`, and an upgrade from `0.8.0` or earlier stops the workers before the
API, as the [`0.9.0` notes](hangar-v0.9.0.md) describe.

If you run `0.9.8-rc.1`, nothing changes but the version: `0.9.8` is built
from the `0.9.8-rc.1` source with its own release notes, and no application
code, chart, value or setting changes since that candidate. Upgrade by the
stable path above, because the candidate's script refuses `0.9.8` as a newer
release: on Compose and Swarm run `./setup.sh update-script` first, back up,
run `./setup.sh upgrade`, then on Compose `./setup.sh start`. Use the
`v0.9.8` all-in-one image, or on Kubernetes run `helm upgrade` with
`--version 0.9.8`; only the images and the version change, and the values
need no change.

Product version is `v0.9.8`, Git tag `hangar-v0.9.8`, Helm chart version
`0.9.8`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.8`.

## Known limitations and rollback

`0.9.8-rc.1` was the release candidate for this release and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.8`.

A Compose upgrade test of a populated installation from `0.9.7` to `0.9.8-rc.1`
passed. Every image matched the release, no migration ran, `plane.env` changed
only in its release version, the Compose file and the migration script matched
the release assets, and the services came up healthy without restarts. On
`0.9.8-rc.1`, GitHub, GitLab and Gitea refused sign-in while switched off in
God Mode and redirected to the provider once switched on; points estimates
refused values that are not numbers, and burndown, progress and analytics
worked with such a value already stored; a v1 API intake item with a
256-character name got 400 and one with 255 characters was created; and the
phone layout, the expanded rows, the property dropdowns of the create dialog,
the translations and the build dialog's "Built on Plane 1.5.2" behaved as these
notes describe. `0.9.7` failed the same checks. God Mode sessions opened before
the upgrade stayed signed in, and the database showed no errors. The test used
test credentials and did not complete a sign-in with a real provider. Swarm,
Helm and the all-in-one image were not run, and the dialog dropdown check was
driven by Playwright with real mouse events, not by a person. It found no new
limitation.

The previous stable release, for upgrades and rollback, is `0.9.7`. The
release pipeline qualifies the Compose upgrade from `0.9.7` before it
publishes this release: `0.9.7` is installed from its release assets, filled
with data, backed up, upgraded with this release's script, and the backup is
restored into a fresh installation.

The known limitations of `0.9.7`, which its
[release notes](hangar-v0.9.7.md#known-limitations-and-rollback) list, still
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

Points estimate values that are not numbers stay stored after the upgrade and
count as 0, as the second upgrade note says.

**Rolling back to `0.9.7`** needs no schema change, no queue drain, no worker
stop and no change to `plane.env` or the Helm values: only the images and the
version change. On Compose run `HANGAR_RELEASE=v0.9.7 ./setup.sh upgrade` and
then `./setup.sh start`; on Swarm run `HANGAR_RELEASE=v0.9.7 ./swarm.sh
upgrade`; use the `v0.9.7` all-in-one image (an installation that follows the
`stable` tag has to name `v0.9.7`, because `stable` now points to `0.9.8`); on
Kubernetes run `helm upgrade` with `--version 0.9.7`. The release check in this
release's script never refuses an older release, so it does not stand in the
way of a rollback. Everything created on this release stays readable there.

A rollback changes no data. Providers switched on in God Mode stay switched
on, which `0.9.7` ignores for GitHub, GitLab and Gitea. The expanded rows
stored in each browser stay there unread, because `0.9.7` does not keep
expanded rows across a refresh.

Rolling back brings back:

- GitHub, GitLab and Gitea sign-in through a provider switched off in God
  Mode while its credentials are stored;
- points estimate values that are not numbers, and burndown and totals that
  fail on such a value;
- a server error for a v1 API intake item with an over-long name, and a
  recent visit write that can fail when two visits happen at once;
- the `0.9.7` web app: the earlier phone layout, expanded rows that close on
  a refresh, the earlier attachment names and types, dialog
  clicks that reach the page behind them, editor links that the page follows
  as well, and the earlier translations.

Rolling back further, to `0.9.6`, works as the
[`0.9.7` notes](hangar-v0.9.7.md#known-limitations-and-rollback) describe.
Rolling back to `0.9.8-rc.1`, `0.9.7-rc.1`, `0.9.6-rc.2`, `0.9.6-rc.1`,
`0.9.5-rc.1`, `0.9.4-rc.2`, `0.9.4-rc.1`, `0.9.3-rc.1`, `0.9.2-rc.1`,
`0.9.1-rc.1`, `0.9.0-rc.1` or `0.9.0-rc.2` is not supported, because they are
superseded.
