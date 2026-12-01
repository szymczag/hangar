## Security and privacy

> [!NOTE]
> **Changes since `0.9.0-rc.1`.** These notes cover everything `0.9.0`
> brings compared with `0.8.0`. The second candidate adds:
>
> - signing in to the web app could freeze the page in `0.9.0-rc.1`; fixed
>   (first item under Migrations and compatibility). Every password sign-in
>   in the web app, and opening `/` while signed in, was affected;
> - after a password reset, the web app's sign-in now shows a success
>   notice, as the published boards' sign-in already did;
> - a correction: the `0.9.0-rc.1` notes said that the `react-router` update
>   changes no behaviour. It does, as the dependency paragraph below
>   describes, and the sign-in freeze came from it;
> - for automation that signs in with a password, the per-email sign-in
>   budget now has its own upgrade note and known limitation;
> - a known limitation: without email delivery, the web app's sign-in still
>   offers "Forgot your password?";
> - the queue check for a Swarm rollback, and a note for Compose with an
>   external broker.
>
> Nothing else changed since `0.9.0-rc.1`: the `api`, `space`, `admin`,
> `live` and `proxy` code is the same. Items that are new in this candidate
> say so.

**Sign-in is limited per account as well as per address.** Up to and including
`0.8.0`, sign-in was limited only per client address
(`AUTHENTICATION_RATE_LIMIT`). Each attempt now also spends a budget kept for
the submitted email, checked after the per-address limit and before the
account is looked up or a credential is checked:

- `ACCOUNT_SIGNIN_RATE_LIMIT` (default `20/hour`): password sign-in and
  sign-up, in the app and on published boards.
- `ACCOUNT_MAGIC_RATE_LIMIT` (default `30/hour`): magic-code generation,
  sign-in and sign-up, in the app and on published boards. Passwords and magic
  codes have separate budgets, so a spent password budget does not block
  magic-code sign-in, and the reverse.
- `ADMIN_SIGNIN_RATE_LIMIT` (default `10/hour`): the God Mode sign-in and the
  first-administrator sign-up. The app and the boards never check this budget,
  so a lockout in the app cannot lock the console. A God Mode attempt also
  counts once against the email's `ACCOUNT_SIGNIN_RATE_LIMIT` budget, because
  the administrator's password works in the app too, but is never refused by
  it.

Each budget counts the attempts from every address together, and counts an
email that has no account exactly as one that has. A refusal is the same answer
the per-address limit gives. A successful sign-in or a password reset does not
reset a budget.
OAuth, OIDC and SAML sign-in, and sessions already signed in, are not affected.
Because anyone who knows an email can spend its budget, the
[sign-in rate limits guide](../sign-in-rate-limits.md) lists, for each budget,
what someone else can block, what the account holder can still do, and how to
recover. `manage.py clear_signin_budget <email>` clears one email's budgets
(`--scope account`, `magic`, `admin`, `reset`, `session` or `all`), for example
for an administrator locked out of God Mode. A browser that signed in before is
not exempt from a spent budget: the exemption would be a credential of its own
that could be copied, and every locked-out case already has another way in
(magic codes, the reset link or the command).

**Forgot-password now answers the same way for every address, and only accounts
that may use a reset link get one.** The forgotten-password request, in the
app and on published boards, no longer reads the account. Behind its limits and
the instance, mail and email-format checks, every request hands the work to a
background task and gets the same answer, whether the account exists, is
deactivated or signs in through an identity provider. The task decides whether
a link is sent:

- Only an existing account that is not deactivated, not a bot account and not
  bound to an identity provider gets a reset email. A provisioned account that
  never signed in, and one that signs in with magic codes, still get one.
- A reset link follows the same rule when it is used. A link for a
  deactivated, bot or federated account answers as an invalid link, exactly
  like a bad one.
- With the message broker down, the request answers the same way for every
  email and logs `Password reset task could not be queued` with the error
  type. Before, it answered 500 for known accounts only, so alert on that log
  line instead of on 5xx from this route, and alert on
  `Password reset task dropped` too: the task sends nothing when the
  instance's web or Spaces URL is not configured.
- Neither the request nor the task logs the email. The workers' own log lines
  for a message they cannot handle no longer contain the message.
- The link is built from the instance's configured addresses only, and its
  query string is encoded.

**Password reset links stay out of the address bar, the Referer and the access
logs.** The reset pages of the web app and of published boards now:

- read the link once and remove it from the address bar and the browser
  history straight after the page loads, before anything is typed;
- render no form for a missing or malformed link, only the invalid-link
  message and a way to ask for a new one;
- send `Referrer-Policy: strict-origin`, so their requests name only the
  origin. Every other page of the web app and the boards keeps
  `strict-origin-when-cross-origin`;
- build the form's address only from a well-formed link. The web page keeps
  its button disabled until the CSRF token has arrived.

The access logs of the `web` and `admin` images now record the requested path
only, without its query string and without the Referer. The `space` server's
access log records the path only, cut after a `reset-password` segment. The
bundled Caddy writes no access log, and the API already logged paths without
query strings.

**Password resets and current-password confirmations have their own limits.**

- `ACCOUNT_RESET_RATE_LIMIT` (default `5/hour`): forgotten-password requests
  per submitted email, from any address, counted and refused alike whether the
  account exists or not. A refused request sends no email. The
  forgotten-password lookup now matches the email regardless of case and
  surrounding whitespace.
- `PASSWORD_RESET_RATE_LIMIT` (default `10/minute`): new passwords set from a
  reset link, per client address, checked before the link is read. It is
  separate from the sign-in limit.
- `SESSION_PASSWORD_RATE_LIMIT` (default `10/hour`): checks of the current
  password from a signed-in session, per account and from any address: a
  password change, adding or removing an email encryption key, and the God Mode
  account-linking and identity-import confirmations. A reset link is not
  limited by it, and the new password ends the account's other sessions.
- A reset link that names no account now gets the invalid-link answer on both
  surfaces. Before, some of them answered 500.

**Behaviour change: the API refuses a malformed origin list at startup and
never allows every origin.** Up to and including `0.8.0`, an empty
`CORS_ALLOWED_ORIGINS` allowed every origin, with credentials, and the entries
were used unchecked. Now:

- each entry must be an `http` or `https` origin, a scheme and a host with an
  optional port. A path, query, fragment or user information, another or a
  missing scheme, `*`, `null`, an unreplaced `${...}`, an IPv6 zone ID, an
  IPv4-mapped IPv6 address, or a numeric host that is not dotted decimal (such
  as `127.1`) stops the API, the migrator, the workers and the scheduler at
  startup, and every management command, naming the entry's position;
- an empty or unset list allows only the origins of `WEB_URL`,
  `APP_BASE_URL`, `ADMIN_BASE_URL` and `SPACE_BASE_URL`, and nothing when none
  is set;
- the trusted origins of the CSRF check remain the operator's
  `CORS_ALLOWED_ORIGINS` entries, now validated, and never the derived ones.

**Behaviour change: recorded client addresses follow NUM_PROXIES, and with
NUM_PROXIES set, IPv6 clients in one /64 share a rate-limit budget.** The API
now reads the client address in one place, for its request log, the API
activity log, the session record, the last sign-in and sign-out addresses,
security keys and its per-address limits:

- `NUM_PROXIES` selects the entry of `X-Forwarded-For` counted from the right.
  With it unset, recorded addresses use the rightmost entry. Before, they used
  the leftmost, which the client writes. Stored addresses are not rewritten.
- With `NUM_PROXIES` set (or `0`, or no `X-Forwarded-For`), per-address limits
  key an IPv4 client on its address and an IPv6 client on its /64 network
  (`THROTTLE_IPV6_PREFIX`). With it unset they keep keying on the whole
  `X-Forwarded-For` header, as before. The Content-Security-Policy report cap
  is per /64 either way. Teredo addresses stay per address.
- An entry with a port gives its address; an entry in brackets must be IPv6,
  and a port must be 1 to 65535. Long headers and entries are cut before they
  are parsed.
- The cap on Content-Security-Policy reports is now per client address, not
  one cap for everyone behind the proxy.

**Every route that stores a file shares the per-user upload limit.** In
`0.8.0` only new uploads on the project asset endpoint were limited. Every
upload, attachment, avatar, cover, logo, branding image and file copy, from the
app, published boards and the API, now spends the same per-user budget
(`ASSET_UPLOAD_RATE_LIMIT`, 60 a minute by default), whether it comes from a
session or an API key. Finishing, reading, restoring and deleting an upload are
not counted.

- Duplicating a page spends one unit per image it embeds and never stores more
  copies than it was charged for. A page with more images than the whole budget
  is refused, and the web app now says so instead of "try again later". Page
  duplication also has its own limit, `PAGE_DUPLICATE_RATE_LIMIT` (30 a minute
  per user by default).
- When the limit refuses a page copy or an attachment, the web app says how
  long to wait.

**Behaviour change: every rate setting is checked at startup.**
`AUTHENTICATION_RATE_LIMIT`, `API_KEY_RATE_LIMIT`, `ANON_RATE_LIMIT`,
`ASSET_UPLOAD_RATE_LIMIT`, the `ADMIN_WEBAUTHN_*_RATE` and `RUNNER_API_*_RATE`
variables were read unchecked up to `0.8.0`, so a malformed value broke the
requests they limit. Every rate now takes DRF's `<count>/<period>` form with a
count of at least one, and a malformed value stops the API, the migrator, the
workers and the scheduler at startup, and every management command, naming
the variable. `NUM_PROXIES` must be empty or an integer from
0 to 10.

The `react-router` packages are raised to 8.5.1 and `cross-spawn` to 7.1.2,
which fix the advisories GHSA-mjj8-rxh9-q8f5, GHSA-2rq8-3rm6-2w8f,
GHSA-qhgm-jj2j-75wj and GHSA-ghv9-86vm-4v8m. The published boards render on
the server, so the server-rendering fix applies to them directly. The
`react-router` update does change behaviour: from 8.5, the router renders the
outgoing page again while a navigation is under way. In the web app that
exposed a redirect made during rendering, which froze the page after sign-in
in `0.9.0-rc.1`. This release fixes the redirect, as the first item under
Migrations and compatibility describes, and keeps `react-router` at 8.5.1.

## Migrations and compatibility

**Signing in to the web app no longer freezes the page.** New in this candidate.
In `0.9.0-rc.1`, a signed-in user who landed on `/` was sent to their workspace
again and again without the workspace ever opening, and the tab stopped
responding. Every password sign-in in the web app ends on `/`, so every one was
affected, and so was opening `/` while signed in. A direct link to a page inside
a workspace, the published boards and God Mode were not affected, and `0.8.0`
was not affected. Now:

- the web app sends a signed-in user from `/` to their workspace once, and a
  user who is not signed in, or not yet onboarded, from a workspace page to
  the sign-in or onboarding page once;
- these redirects, and those from project settings to the first project,
  from an intake work item's link to the intake, and from a deleted page,
  replace the current history entry instead of adding one, so Back no longer
  returns to the page that redirected;
- if a redirect is interrupted, the web app makes it again instead of leaving
  a blank page.

Reload open web app tabs after the upgrade.

**The web app's sign-in says when a password reset succeeded.** New in this
candidate. After a password reset, the web app's sign-in page showed nothing.
It now shows the same notice as the published boards' sign-in.

**Published boards have forgot-password and reset pages.** A password reset
requested for a published board mailed a link that opened the boards' 404 page,
and the boards' sign-in had no way to ask for a link. The boards now serve both
pages. The password step of the sign-in shows "Forgot your password?" when
email delivery is configured, and after a successful reset the boards' sign-in
says so. Both pages show no form inside a frame, as the sign-in page does.

**Required work item properties are saved with the work item.** The create
work item dialog and the draft move dialog now send property values with the
request that creates the work item. The server checks them by the same rules
as the property values endpoint, including every required property, and saves
the work item and its values together: if a value is refused, no work item is
created, the draft is kept, and the dialog shows the reason. Quick add, intake,
imports and the public API, which send no values, keep working without the
check, as before.

**Moving a draft to a project creates one work item.** Two submits of the same
move could each create a work item. The second now gets the answer a request
after the move gets. If the draft changes while the move is being made, the
move is refused and the dialog asks you to reload the draft and try again.

**Upgrade notes.** Read these before you upgrade from `0.8.0`:

1. **Upgrade the workers before the API.** This release's API hands
   forgotten-password requests to a new background task. A `0.8.0` worker does
   not know it: it discards the message, so no reset email is sent, and it logs
   the whole message, including the email address. The page copy bound needs
   the same order: a `0.8.0` worker fails a page copy this release's API
   queues, and the copied page keeps pointing at the original's images. Stop
   the old workers before the new API serves requests; the messages wait in the
   broker and the new workers handle them.
   - Docker Compose: `./setup.sh upgrade` stops every service and leaves them
     stopped, and `./setup.sh start` starts them on the new images, so the
     scripted upgrade keeps this order. If you upgrade with `docker compose`
     yourself, run `docker compose stop worker mail-worker import-worker` (the
     ones you run) first, then pull and run `docker compose up -d`.
   - Docker Swarm: `./swarm.sh upgrade` removes the stack before it deploys the
     new one, so no old worker runs beside the new API. If you update a running
     stack with `docker stack deploy` yourself, scale the worker services to 0
     first.
   - Kubernetes: scale the `worker`, `mail-worker` and `import-worker`
     Deployments to 0 and wait for their pods to go before `helm upgrade`. The
     upgrade restores their replica counts on the new image.
     [Workers before the API](../kubernetes/operations.md#workers-before-the-api)
     gives the commands.
   - The all-in-one image runs the API and the workers in one container and
     needs no extra step.

   A page copy queued by a `0.8.0` API is still run by this release's workers
   and copies every image, as before. A later release removes that path, so
   let the queue drain before you upgrade past this release. The previous
   forgotten-password task, `forgot_password`, stays registered for the same
   reason and is removed in `0.10.0`: upgrade through a release that has both
   before installing `0.10.0` or later.

2. **Malformed origins stop startup.** A malformed `CORS_ALLOWED_ORIGINS`
   entry, as the security item above lists, now stops the API, the migrator,
   the workers and the scheduler at startup, and every management command; the
   CSRF trusted origins remain the operator's entries, now validated. When
   `CORS_ALLOWED_ORIGINS` is empty, the allowed origins are derived from
   `WEB_URL`, `APP_BASE_URL`, `ADMIN_BASE_URL` and `SPACE_BASE_URL`. A
   browser client that uses cookies from any other origin must be listed. The
   bundled deployments set the list to their public origin and need no change.
3. **Recorded client addresses follow `NUM_PROXIES`.** With `NUM_PROXIES`
   unset, the rightmost `X-Forwarded-For` entry is recorded. Behind the bundled
   proxy alone that is the client; behind more proxies it is the nearest proxy,
   so set `NUM_PROXIES` to the number of proxies that append to the header if
   you run any in front of the bundled one, the ingress controller or the
   Gateway. The API port must be reachable only through a proxy that appends to
   `X-Forwarded-For`; Compose publishes only the proxy, the chart's API Service
   is a ClusterIP Service, and the all-in-one image exposes only 80 and 443.
   While `NUM_PROXIES` is unset the API logs a `SECURITY:` warning at startup.
4. **With `NUM_PROXIES` set, IPv6 clients in one /64 share a per-address
   budget,** and the Content-Security-Policy report cap is per /64 either way;
   while `NUM_PROXIES` is unset, `THROTTLE_IPV6_PREFIX` affects only the
   Content-Security-Policy report cap, as
   [the client address guide](../cross-origin-and-client-address.md) explains.
   If a shared IPv6 network hits limits, raise the rate or set a longer
   `THROTTLE_IPV6_PREFIX` (48 to 128; `128` keys each address on its own; an
   invalid value stops startup). Only the all-in-one image can set it, with
   `-e THROTTLE_IPV6_PREFIX=<n>` or a line in `/app/plane.env`. The Compose and
   Swarm file does not pass it and the chart has no value for it, so there the
   API uses 64.
5. **New rate settings and their defaults.** Each takes DRF's `<count>/<period>`
   form, and a malformed value stops startup:

   | Variable                      | Default     | Limits                                       |
   | ----------------------------- | ----------- | -------------------------------------------- |
   | `ACCOUNT_SIGNIN_RATE_LIMIT`   | `20/hour`   | password sign-in and sign-up, per email      |
   | `ACCOUNT_MAGIC_RATE_LIMIT`    | `30/hour`   | magic codes, per email                       |
   | `ADMIN_SIGNIN_RATE_LIMIT`     | `10/hour`   | God Mode sign-in, per email                  |
   | `ACCOUNT_RESET_RATE_LIMIT`    | `5/hour`    | forgotten-password requests, per email       |
   | `PASSWORD_RESET_RATE_LIMIT`   | `10/minute` | new passwords from a reset link, per address |
   | `SESSION_PASSWORD_RATE_LIMIT` | `10/hour`   | current-password checks, per account         |
   - The rate grammar is stricter than DRF's own: `10/m`, `10/min` and
     `10/minute` are accepted with surrounding whitespace, while `0/minute`,
     `10 /minute`, `+10/minute` and `1_0/minute` stop startup. This now also
     applies to the rates that were read unchecked.
   - `NUM_PROXIES` values from 11 to 999, which `0.8.0` accepted, are now
     refused at startup, and so is any other value that is not empty or an
     integer from 0 to 10; `0.8.0` ignored those with a warning.
   - Every API container must share one `SECRET_KEY`, which the per-email
     budgets are keyed with.
   - To clear a budget, run `clear_signin_budget` with `manage.py` in an API
     container, for example
     `python manage.py clear_signin_budget <email> --scope admin`; the
     all-in-one README gives the command for its container. `--scope session`
     also takes `--user-id <id>`.
   - Raise a rate in `plane.env` if accounts are refused in normal use.
   - **Automation that signs in with a password reaches
     `ACCOUNT_SIGNIN_RATE_LIMIT` quickly.** CI jobs, test suites and bots that
     sign in to the web app or the API with an account's password spend that
     account's budget of 20 an hour, and are then refused like anyone else.
     Before you upgrade an instance that such automation uses, raise
     `ACCOUNT_SIGNIN_RATE_LIMIT` in `plane.env` (or with `-e` on the
     all-in-one image), or, where it can, move the automation to an API key,
     which does not sign in. The Helm chart cannot set the rate, so on
     Kubernetes it stays at `20/hour`.

6. **Also changed:**
   - Deactivated and bot accounts no longer get reset emails, and a reset link
     for a federated account answers as an invalid link.
   - The web and space reset pages send `Referrer-Policy: strict-origin`. Do
     not let a proxy in front of Hangar replace it with `no-referrer`: the
     browser then sends the form's POST without its origin, and the CSRF check
     refuses it.
   - The nginx access log in the `web` and `admin` images now records the path
     only, with no query string and no Referer, in its own format instead of
     nginx's combined format. Update log parsers or dashboards that read the
     old format or rely on those fields.
   - The `react-router` update above changes how the router renders during
     a navigation; this release adapts the web app to it, as the sign-in item
     above describes. The `cross-spawn` update changes no behaviour.

**No migration.** This release adds no database or license migration compared
with `0.8.0` or `0.9.0-rc.1`, and the migrations lockfile is unchanged. The Helm
chart does not change: its templates, values, schema and Secrets are the same as
in `0.8.0`, and it passes none of the new rate settings, so on Kubernetes they
keep their defaults. The Compose and Swarm deployment contract changes in one
place: the published `docker-compose.yml` now passes `ASSET_UPLOAD_RATE_LIMIT`,
`PAGE_DUPLICATE_RATE_LIMIT` and the six rate settings above to the application
containers, and `variables.env` gains those keys with their defaults. The
all-in-one image's `plane.env` gains the six rate settings. The Compose file
also changes as it does in every release: its header names `v0.9.0-rc.2`, and it
pins the Hangar images to this release's digests. Each release builds all seven
Hangar images (`web`, `admin`, `space`, `live`, `api`, `proxy` and the
all-in-one `aio`) afresh, with the release's version and refreshed Alpine
packages, so every image digest changes. Of the application code, compared with
`0.8.0`:

- `api` carries the per-account and reset limits, the forgotten-password task
  and the eligibility rule, the origin checks, the client address and IPv6
  rules, the rate checks, the upload limit on every route, the page copy bound,
  the draft move and required property rules, and the boards' reset answers
  (the Celery workers, the scheduler and the migrator run the `api` image);
- `web` carries the reset page's rules and header, the property values sent
  with the work item, the upload limit and draft change messages, the
  path-only access log, the sign-in fix and the reset notice;
- `space` carries the forgot-password and reset pages, the reset page's
  header and the path-only access log;
- `admin` carries the path-only access log;
- `web`, `space` and `admin` carry `react-router` 8.5.1, and the new
  translations ship in the shared translation files of all three;
- the all-in-one image bundles them all, and its Caddy serves the web reset
  page with `Referrer-Policy: strict-origin`;
- the `live` and `proxy` code is unchanged.

Compared with `0.9.0-rc.1`, only `web` carries code changes: the sign-in fix
and the reset notice above. The `api`, `space`, `admin`, `live` and `proxy`
code is unchanged, and the deployment contract is the same.

`setup.sh` and `swarm.sh` are unchanged since `0.8.0`, apart from the release
each names (`SCRIPT_RELEASE`), which the release workflow writes into them.
The in-app release notes in the web app name this release.

Before you upgrade from `0.8.0`, check `CORS_ALLOWED_ORIGINS` and
`NUM_PROXIES` if you set them, and any rate setting you set, against the rules
above, raise `ACCOUNT_SIGNIN_RATE_LIMIT` if automation signs in with a
password, and plan to stop the workers before the API. From `0.9.0-rc.1` none
of this is new: its workers already run the new task, so they need not be
stopped first.

Upgrade from `0.8.0` or `0.9.0-rc.1`. This is a release candidate, so the
installers do not pick it on their own, and the `0.8.0` and `0.9.0-rc.1`
scripts refuse a newer release than their own. On Compose and Swarm:

1. Let the script replace itself:
   `HANGAR_RELEASE=v0.9.0-rc.2 ./setup.sh update-script`. It downloads and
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
3. Run `HANGAR_RELEASE=v0.9.0-rc.2 ./setup.sh upgrade`, as the owner of
   `plane-app/` or as root.
4. On Compose, the upgrade leaves every service stopped. It ends with
   `PLEASE VALIDATE AND START SERVICES` and the command that starts them:
   check `plane-app/plane.env`, including `NUM_PROXIES`, then run
   `./setup.sh start`. Hangar stays down until you do. On Swarm, the upgrade
   removes the stack and deploys it again itself.
5. For later releases, run `HANGAR_RELEASE=<release> ./setup.sh update-script`
   (or plain `./setup.sh update-script` for the latest stable release) before
   `./setup.sh upgrade`. If you skip it, the upgrade refuses and tells you what
   to run.

On Swarm, use `./swarm.sh` in place of `./setup.sh` in steps 1, 3 and 5.

Use the `v0.9.0-rc.2` all-in-one image, or on Kubernetes stop the workers as
the first upgrade note describes and run `helm upgrade` with
`--version 0.9.0-rc.2`; the values need no change. From `0.9.0-rc.1`, run
`helm upgrade` with `--version 0.9.0-rc.2` without stopping the workers.
Reload open web app and Spaces tabs after the upgrade. Upgrading from a release
older than `0.8.0`, including `0.8.0-rc.1`, also brings what the
[`0.8.0` notes](hangar-v0.8.0.md) and the releases before it describe; read
them first.

Product version is `v0.9.0-rc.2`, Git tag `hangar-v0.9.0-rc.2`, Helm chart
version `0.9.0-rc.2`, and OCI chart `ghcr.io/szymczag/charts/hangar:0.9.0-rc.2`.

## Known limitations and rollback

This is the second release candidate for `0.9.0`. `0.8.0` stays the current
stable release, and the installers keep choosing it unless you name this
release. `0.9.0-rc.1` is superseded by this candidate: do not install it, and
upgrade an installation on it to `0.9.0-rc.2`, which fixes the web app's
sign-in freeze.

God Mode, the published boards, the whole web app and the editor have the
upstream Plane 1.5.0 design. Upstream's restyled to-do checkbox is not taken
yet, so to-do lists keep their current checkboxes. The capacity screens stay in
English, as before. The web app's `custom` theme gets the light treatment of
the Hangar logo, which may not suit a dark custom palette. The recorded
upstream base stays Plane 1.4.0 with the 1.4.3 changes backported.

- Anyone who knows an email can spend its sign-in, magic-code, God Mode and
  forgotten-password budgets. The [sign-in rate limits guide](../sign-in-rate-limits.md)
  describes what stays open and how to recover. To keep a God Mode lockout from
  returning, allow only your administrators' networks to reach `/god-mode/`
  and `/api/instances/admins/`.
- Automation that signs in with a password spends the same per-email budget
  as the person who owns the account, `ACCOUNT_SIGNIN_RATE_LIMIT` (20 an hour
  by default), and is refused once it is spent. Raise the rate or use an API
  key, as upgrade note 5 describes; on Kubernetes the rate cannot be raised.
- Without email delivery, the web app's sign-in still shows "Forgot your
  password?". Selecting it says that email is not configured, and the
  forgotten-password request answers `SMTP_NOT_CONFIGURED`; no link can be
  sent. The published boards' sign-in hides the link in that case.
- A client that leaves out the property values, such as quick add, intake,
  imports and the public API, can still create a work item without its
  required properties; for those the check stays in the property values
  endpoint and in the web app.
- When the upload limit refuses an image pasted, dropped or picked into the
  editor, the editor shows no message; a refused copy of an existing image
  shows "Error loading image".
- The Helm chart does not pass the upload, page duplicate, sign-in, reset and
  session rates and cannot set `THROTTLE_IPV6_PREFIX`; there they keep their
  defaults. The all-in-one image's `plane.env` does not list the upload and
  page duplicate rates; set them with `-e` or a line in `/app/plane.env`.
- An image pasted into a create dialog that is closed without saving stays a
  pending image of its project, readable only by its uploader. Nothing sweeps
  such images yet.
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
- Live server logs written before `0.7.0-rc.2`, API logs written before
  `0.8.0-rc.1`, and web, admin and space access log lines written before
  `0.9.0-rc.1` keep whatever they recorded. Earlier access log lines may
  contain reset links and Referer values.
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

**Rolling back to `0.8.0`** needs no schema change and no change to the Helm
values: only the images change. Everything created on this release stays
readable there. First empty the queue of this release's messages: messages
for the new forgotten-password task, and page copies this release's API
queued, are discarded or failed by a `0.8.0` worker, which also logs the
forgotten-password messages whole, email included. Before rolling back, stop
the API (on Kubernetes, scale it to 0) and let this release's workers drain
the queue. If such messages remain, keep the `0.8.0` workers stopped until they
are gone: drain them with a worker of this release or purge them, or roll
forward instead. The same applies after an automatic rollback of a failed
`helm upgrade` if new API pods served requests before it.
[Rolling back from a release that added a background task](../kubernetes/operations.md#rolling-back-from-a-release-that-added-a-background-task)
describes it for Kubernetes. On the other deployments:

- On Compose, in `plane-app`, run
  `docker compose -f docker-compose.yaml --env-file plane.env stop api` and
  wait until
  `docker compose -f docker-compose.yaml --env-file plane.env exec plane-mq rabbitmqctl list_queues -p plane name messages`
  shows the queues empty (use your `RABBITMQ_VHOST` if you changed it from
  `plane`; with an external broker, check its queues instead), and only then
  run `HANGAR_RELEASE=v0.8.0 ./setup.sh upgrade`, which stops everything
  together.
- On Swarm, scale the `api` service to 0
  (`docker service scale <stack>_api=0`) and, on the node that runs the
  `plane-mq` task, wait until
  `docker exec $(docker ps -q -f name=<stack>_plane-mq) rabbitmqctl list_queues -p plane name messages`
  shows the queues empty (with your `RABBITMQ_VHOST` in place of `plane` if
  you changed it, or the queues of your external broker), and only then run
  `HANGAR_RELEASE=v0.8.0 ./swarm.sh upgrade`.
- On the all-in-one image, run `supervisorctl stop api` in the container and
  wait for the queues on the broker that `AMQP_URL` names to empty before
  replacing the container.

Purging empties the whole queue, including unrelated background work.

Rolling back brings back sign-in limited per address only, forgotten-password
requests whose work depends on the account, reset emails and working reset links
for deactivated and bot accounts, the 404 behind a published board's reset link,
a web reset page that keeps the link in the address bar and sends
`strict-origin-when-cross-origin`, `web` and `admin` access logs in the combined
format with query strings and Referer, a `space` access log with query strings,
an empty `CORS_ALLOWED_ORIGINS` that allows every origin with credentials,
unchecked origin entries, recorded client addresses taken from the leftmost
`X-Forwarded-For` entry, IPv6 clients limited per address when `NUM_PROXIES` is
set, the Content-Security-Policy report cap shared by everyone behind the proxy,
rate settings read unchecked, `NUM_PROXIES` up to 999, the upload limit on the
project asset endpoint only, page copies without a bound, required property
values written after the work item, the double draft move, the reset and
current-password limits removed, no forgot-password link on the boards' sign-in,
no `clear_signin_budget`, no reset notice on the web app's sign-in, and
`react-router` 8.3.0 and `cross-spawn` 7.0.6 with the advisories above. The
Compose file of `0.8.0` does not pass the new rate settings, so their keys in
`plane.env` have no effect there. The release check in this release's script
never refuses an older release, so it does not stand in the way of a rollback.
Rolling back to `0.9.0-rc.1` is not supported, because it is superseded and its
web app freezes after sign-in.
