# Sign-in rate limits

Hangar limits password and magic-code sign-in, password resets and in-session
password confirmations per client address and per account. A request has to pass
the per-address limit and the account budget for its route.

| Limit                            | Variable                      | Default     | Keyed on                     |
| -------------------------------- | ----------------------------- | ----------- | ---------------------------- |
| Per address                      | `AUTHENTICATION_RATE_LIMIT`   | `10/minute` | The client address           |
| Per account, passwords           | `ACCOUNT_SIGNIN_RATE_LIMIT`   | `20/hour`   | The submitted email (hashed) |
| Per account, magic code          | `ACCOUNT_MAGIC_RATE_LIMIT`    | `30/hour`   | The submitted email (hashed) |
| Per account, God Mode            | `ADMIN_SIGNIN_RATE_LIMIT`     | `10/hour`   | The submitted email (hashed) |
| Per account, forgotten password  | `ACCOUNT_RESET_RATE_LIMIT`    | `5/hour`    | The submitted email (hashed) |
| Per address, reset link          | `PASSWORD_RESET_RATE_LIMIT`   | `10/minute` | The client address           |
| Per account, in-session password | `SESSION_PASSWORD_RATE_LIMIT` | `10/hour`   | The signed-in account        |

All take DRF's `<count>/<period>` format, where the period is `second`,
`minute`, `hour` or `day` (or any word starting with `s`, `m`, `h` or `d`). A
malformed value, such as `0/hour` or `unlimited`, stops the API at startup and
names the variable.

## Why there are both

The per-address limit keys on the client address. The API reads that address
from `X-Forwarded-For`, and how much of that header it trusts is set by
`NUM_PROXIES`. When `NUM_PROXIES` is unset, the API uses the whole header,
part of which the client writes. A client can then present a different address
on each request and is no longer bounded by the per-address limit.

The account budgets do not depend on the address. Each bounds how many attempts
can be made against one email address in a window, wherever the attempts come
from.

Set `NUM_PROXIES` to the number of HTTP proxies between the client and the API
that append to `X-Forwarded-For`. With the bundled proxy alone this is `1`; add
one for each load balancer or CDN in front of it. In Kubernetes the value is
`application.numProxies`. A value that is too low keys every client on the
nearest proxy's address, so everyone shares one per-address budget. Hangar does
not pick a default because the right number depends on the deployment.

When the production settings load with `NUM_PROXIES` unset, the API logs a
`SECURITY:` warning at startup that names this exposure and points here.
Nothing else changes: the warning is informational.

Only the rightmost entries of `X-Forwarded-For`, one per proxy that appends,
come from your proxies. The bundled proxy keeps the entries the client sent and
appends to them, so everything left of those entries is what the client sent.

The logs and sign-in records read the client address with the same
`NUM_PROXIES`, by position counted from the right; unset, they record the
rightmost entry. With `NUM_PROXIES` set, a throttle never falls back to the
connection's peer address when the selected entry is not an address.

The per-address limits key an IPv6 client on its /64 (`THROTTLE_IPV6_PREFIX`,
48 to 128), so every address in one /64 shares one budget; IPv4 is keyed per
address, and a Teredo address (`2001::/32`) on all 128 bits. Every bit below 64
widens the set of users one client can lock out; a longer prefix is the safe
direction. The account budgets are not affected. See
[cross-origin-and-client-address.md](cross-origin-and-client-address.md#the-client-address).

## Which routes spend which budget

- **Passwords** (`ACCOUNT_SIGNIN_RATE_LIMIT`): password sign-in and sign-up, in
  the app and on published boards (spaces).
- **Magic codes** (`ACCOUNT_MAGIC_RATE_LIMIT`): magic-code generation, sign-in
  and sign-up, in the app and on published boards.
- **God Mode** (`ADMIN_SIGNIN_RATE_LIMIT`): the God Mode sign-in and the
  first-administrator sign-up. The app and published boards never spend or
  check it, so exhausting an account's application budget cannot lock the
  console. A God Mode attempt also records one unit of the password budget,
  because the administrator's password works in the app too, but a God Mode
  attempt is never refused by the password budget.

- **Forgotten password** (`ACCOUNT_RESET_RATE_LIMIT`): the forgotten-password
  request, in the app and on published boards. Each request may send a reset
  email, so the budget bounds both the mail one address can be sent and the
  reset links in circulation for it. The request keeps the per-address limit
  (`AUTHENTICATION_RATE_LIMIT`) in front of it.

Within a budget, every route shares one count per email: three password attempts
in the app and two on a board spend five units of the same password budget. The
budgets are separate from each other: a spent password budget does not block
magic-code sign-in, and a spent magic-code budget does not block passwords.

The magic-code routes also keep their own per-email caps, which predate these
budgets: at most four codes are issued per email in a ten-minute window, and
each code can be checked at most five times before it is discarded. Both are
counted atomically in Redis. They allow up to twenty code checks per email
every ten minutes with no longer window; the magic-code budget bounds them over
the hour.

A route inventory test fails when an anonymous route that checks a password or
a magic code does not spend the matching budget, when a route that issues a
reset email does not spend the forgotten-password budget, when a route that
checks a reset link does not carry the reset-link limit, or when a signed-in
route that checks the account's current password does not carry the in-session
limit (below).

These routes are not covered by an account budget, because they do not check a
password or code for an email from an anonymous caller: the email check that
decides which sign-in form to show, OAuth, OIDC and SAML sign-in (the identity
provider checks the credentials) and the God Mode second-factor steps (they
have their own limits).

## Forgotten-password requests

The forgotten-password request, in the app and on published boards, does the
same work for every email. In order:

1. The per-address limit (`AUTHENTICATION_RATE_LIMIT`).
2. The per-email `reset` budget (`ACCOUNT_RESET_RATE_LIMIT`).
3. The instance check: an instance that is not set up answers `400`
   `INSTANCE_NOT_CONFIGURED`.
4. The mail check: an instance without mail delivery answers `400`
   `SMTP_NOT_CONFIGURED`.
5. Email validation: an invalid email answers `400` `INVALID_EMAIL`.
6. One background task, `send_password_reset_email`, is enqueued with the
   trimmed, lowercased email and the surface (`app` or `space`), and the
   request answers `200` with `Check your email to reset your password`.

None of these steps reads the account. Steps 3 to 5 depend only on the instance
and on the email's syntax. The answer -- status, body and headers -- and the
enqueued call are the same for an email with an account and one without, for a
federated account and for a deactivated one.

The task looks the account up and decides whether it gets a reset link. Issuing
a link and using one follow the same rule:

- An account that exists, is not deactivated, is not a service account and is
  not bound to an identity provider gets one email with a link. That includes
  an account whose password was set automatically, such as one that signs in
  with magic codes (the link is how it chooses a password), and a provisioned
  account that has not signed in yet.
- An account is deactivated when it is inactive and has a recorded sign-out
  time, which deactivation always sets. Sign-in uses the same definition, so an
  account that sign-in refuses as deactivated gets no link, and one that
  sign-in would activate gets one.
- An unknown email, a deactivated account, a service account and an account
  bound to an identity provider get no email, and no reset token is created
  for them.
- The link's base URL comes from the instance settings for the surface
  (`APP_BASE_URL` or `WEB_URL` for the app, `SPACE_BASE_URL` and
  `SPACE_BASE_PATH` for published boards), never from the task message. A
  message naming any other surface is dropped and logged without its content.
- The link is valid for one hour (`PASSWORD_RESET_TIMEOUT`), or until the
  password changes.
- A retried task sends one email: the email's idempotency key is derived from
  the task id and the account, not from the token, so a retry finds the
  message the first attempt recorded.
- If the mail server cannot be reached, the task runs again up to five times
  within eight minutes. Each attempt creates a new link, and none is sent once
  the password, the last sign-in or the email of the account changed.

If the task cannot be enqueued, for example because the message broker is down,
the request still answers `200` with the same body, for every email, and logs
the failure by its exception type. While the broker is down, each request waits
for the enqueue to give up (a few seconds), which the per-address and per-email
limits bound. No reset email is sent while the broker is down; the person asking
can request again once it is back.

Neither the request nor the task writes the email to the log. A failure inside
the task is logged by its exception type only, because a mail error can carry
the recipient's address. The worker's log redacts task arguments from the
lines it writes for a task it runs, and rewrites the lines its consumer writes
for a message it cannot run -- an unregistered task name, an invalid or
undecodable message, or one with no known destination -- to name only the task
or the error type, without the message body, headers or delivery information.
From the release after `0.9.16` on, the lines for a task that fails also leave out
the text of the error and keep its type and stack frames. These redactions
are in the worker of this release; an older worker does not have the later ones.

### Upgrading: workers before the API

A release whose API enqueues a task name that the previous release's worker does
not register is deployed workers first, then the API: no worker of the previous
release may consume from the queue once the new API serves requests. The
release that introduces `send_password_reset_email` is one. A worker older than
the API discards a message for a task it does not know, so a reset request
handled during that window sends no email, and a worker of `0.8.0` or earlier
writes the whole message, including the email, to its error log, because its
consumer lines are not yet redacted.

The safe sequence is to stop the old workers, then upgrade: messages wait in the
broker, and the new workers consume them once they start. Background work is
delayed for the length of the upgrade, not lost.

- Docker Compose:
  `docker compose stop worker external-worker mail-worker import-worker` (the
  ones that run), then pull and `docker compose up -d` as usual. The migrator
  runs first and the workers start on the new image.
- The all-in-one image runs the API and the workers in one container, so
  replacing the container upgrades both together and needs no extra step.
- Kubernetes: see
  [Workers before the API](kubernetes/operations.md#workers-before-the-api).

On Docker Compose, the messages survive a new RabbitMQ container only if both
releases are newer than 0.9.15. Otherwise let the queues run empty before you stop
the workers, as
[the Compose guide](../deployments/cli/community/README.md#let-the-background-tasks-finish-first)
describes.

Rolling back from such a release has the reverse problem: the queue can still
hold messages for the added task, which the older worker discards; a worker of
`0.8.0` or earlier also logs them whole. Before rolling back, stop the API and
let the newer workers drain the queue. If messages for the added task remain,
keep the older workers stopped until they have drained; older workers never
drain them. Drain them with a worker of the newer release, or purge that task's
messages; otherwise roll forward instead. The same applies after an automatic
rollback of a failed upgrade if new API pods served requests before it: check
the queue before the older workers run. For Kubernetes, see
[Rolling back from a release that added a background task](kubernetes/operations.md#rolling-back-from-a-release-that-added-a-background-task).

The earlier task, `forgot_password`, stays registered so that messages already
queued when the new release is deployed are still delivered. It is removed in
Hangar 0.10.0; upgrade through a release that has both before installing 0.10.0
or later, so the queue drains first.

## Reset links

Each surface's link opens a page that surface serves: the app's reset page
(`/accounts/reset-password`) for a request from the app, and the published
boards' reset page (`<SPACE_BASE_URL><SPACE_BASE_PATH>accounts/reset-password/`)
for a request from a board's sign-in page, where "Forgot your password?" opens
the request form when email delivery is configured (the email typed on the
sign-in form goes to it in the browser's navigation state, not in the URL; an
`email` query parameter is still read when the page is opened by hand). Each page posts the new
password, with the link's uid and token as the path, to its own surface's reset
endpoint. Both reset pages follow the same rules:

- The page reads the uid and token once when it opens and immediately removes
  them from the address bar and the history entry (`history.replaceState`,
  `hooks/use-reset-link.ts` in `apps/web` and `apps/space`), keeping the email
  and the router's state for the entry.
- The page is served with `Referrer-Policy: strict-origin`: requests from it
  carry only the origin, never its path or query. The web image's nginx sends
  it from a block of its own for `/accounts/reset-password` (with or without
  the trailing slash), the all-in-one image's Caddy from a route for exactly
  those two paths, and
  space's server from `entry.server.tsx`; every other page keeps
  `strict-origin-when-cross-origin`. No bundled proxy or the Helm ingress sets
  `Referrer-Policy`; a proxy you put in front of Hangar must not replace it
  either. `no-referrer` must not be used there, because the browser then sends
  `Origin: null` with the form's POST and the API's CSRF check refuses it.
- The page builds the form's target only from a well-formed link: a uid of
  `^[A-Za-z0-9_-]{1,64}$` and a token of `^[0-9a-z]{1,16}-[0-9a-f]{1,64}$`,
  each percent-encoded into the path. A missing or malformed link renders no
  form, only the `INVALID_PASSWORD_TOKEN` banner and a link to request a new
  one.
- The form's submit button stays disabled until the CSRF token has arrived.

A successful reset lands on that surface's sign-in page (`?success=True`, which
the boards' sign-in page shows as a notice); every refusal returns to the same
surface's reset page with an `error_code`, never with the link.

No bundled component writes a reset link to a log:

- The bundled Caddy (`apps/proxy/Caddyfile.ce`, `Caddyfile.aio.ce`) has no
  `log` directive, so it writes no access log.
- The web and admin images' nginx logs the path the client requested, as sent
  (from `$request_uri`, cut at `?`): no query string and no `Referer`, which on
  the app's reset page would repeat the link.
- Space's server (`react-router-serve`) logs each request with its path only,
  cut after a `reset-password` segment (`app/access-log-redaction.server.ts`),
  whether the response finished or the client aborted the request.
- The API runs without gunicorn or uvicorn access logs; its request log
  (`plane.api.request`) has no query string and replaces the token segment of
  `/auth/reset-password/…` and `/auth/spaces/reset-password/…`. Django's own
  `django.request` and `django.security.csrf` lines, which name the path,
  print only with `DEBUG` on.

A proxy or ingress you put in front of Hangar has its own access log; configure
it the same way.

A reset link works only for an account that may be sent one (see
"Forgotten-password requests" above). A valid link for a deactivated, service
or federated account gets the same answer as a bad link:
`INVALID_PASSWORD_TOKEN`, and the password does not change.

Setting a new password from a reset link is limited per client address
(`PASSWORD_RESET_RATE_LIMIT`, default `10/minute`), in its own scope: finishing
a reset never spends the sign-in limit, and attempts against the reset form
never lock sign-in. The limit applies before the link is decoded or checked. A
refusal redirects to the reset page with error code `5900`
(`RATE_LIMIT_EXCEEDED`), like any other refusal of the link.

## In-session password confirmations

Some signed-in actions ask for the account's current password again: changing
the password, adding or removing an email encryption key, and the God Mode
account-linking and identity-import confirmations. Each request that submits
the current password spends one unit of the signed-in account's budget
(`SESSION_PASSWORD_RATE_LIMIT`, default `10/hour`) before the password is
checked:

- The budget is keyed on the account, not the client address, so requests from
  many addresses share it. All of these actions share one budget per account.
- A request that does not submit the current password spends nothing; it cannot
  reach a password check.
- A correct password spends a unit too, and does not clear the budget.
- A refusal is `429` with error code `5900` (`RATE_LIMIT_EXCEEDED`) and a
  `Retry-After` equal to the whole window of `SESSION_PASSWORD_RATE_LIMIT` in
  seconds (`3600` with the default `10/hour`). It is a constant, not the time
  until the oldest attempt ages out: an attempt may be allowed earlier.
- The count uses the same atomic sliding window as the account budgets. The
  key holds the account id, not the email.
- Password change also keeps its per-address limit (`AUTHENTICATION_RATE_LIMIT`).

Only someone holding a signed-in session of the account can spend this budget:
the account holder, or whoever has taken one of its sessions. The way out does
not depend on it: a reset link (requested from the sign-in page) is not limited
by this budget, and setting a new password ends every other session of the
account, the one spending the budget included. The budget also recovers as
attempts age out, and `clear_signin_budget --scope session` clears it (below).

## How the budgets behave

- **The email is normalised and validated.** Surrounding whitespace is removed
  and the address is lowercased, the same way the sign-in forms compare it.
  ` User@Example.com` and `user@example.com` share one budget. Input that is not
  a syntactically valid email spends nothing; the route refuses it as an
  invalid email without checking a credential.
- **No email is stored.** The Redis key is an HMAC-SHA256 of the normalised
  email under the instance `SECRET_KEY`. Every API process must run with the
  same `SECRET_KEY`, or each would count separately. Rotating `SECRET_KEY`
  starts every budget afresh.
- **The count is atomic.** Each budget is a sliding window kept in Redis by one
  script that drops expired attempts, counts, and records the new one in a
  single step, using the Redis server's clock. Concurrent attempts cannot
  overrun it.
- **Every attempt counts, before the credential check.** The unit is spent
  before the account is looked up and before the password or code is checked.
  A refused attempt never reaches either.
- **Unknown emails count the same as known ones.** An email that has no account
  spends budget exactly as one that has, and is refused at the same point. The
  budgets therefore say nothing about whether an account exists.
- **A refusal looks like the per-address refusal.** The JSON routes (magic-code
  generation and the forgotten-password request) answer `429` with error code
  `5900` (`RATE_LIMIT_EXCEEDED`), the same body as the per-address refusal; the
  form routes redirect back to the sign-in page with the same code. The sign-in
  screens show "Please try again later".
- **`Retry-After` is the whole per-address period.** A per-email refusal sends
  `Retry-After` equal to the period of `AUTHENTICATION_RATE_LIMIT` in seconds:
  `60` with the default `10/minute` (`3600` for an `/hour` rate, `86400` for
  `/day`). It is a constant. It is not derived from the email's attempts, their
  age or the budget's window, so it says nothing about the account, whether it
  exists, or how far its budget is spent. A client that retries after it may
  still be refused while the budget stays spent. (The per-address refusal itself
  sends the time left in the address's window, which is at most this value.)
- **A request the per-address limit refuses spends nothing of a budget.** One a
  budget refuses has still spent its per-address unit.
- **A successful sign-in does not clear a budget.** Clearing it would let
  someone who knows one valid credential for an account reset the counter and
  keep guessing against it. A budget recovers on its own as attempts age out of
  the window.
- **A password reset does not end a lockout either.** The budget counts
  attempts against the email, not the password; it recovers with time or with
  the command below.
- **The forgotten-password answer does not depend on the account.** Known and
  unknown emails get the same answer while the budget lasts, spend it alike and
  are refused alike, and a refused request sends no email. An allowed request
  enqueues the same task for every email and never reads the account (see
  "Forgotten-password requests" above).

## The cost: budgets others can spend

A budget that does not depend on who is asking can be spent by someone other
than the account holder. For each one, this is what such a party can block,
what the account holder can still do, how to recover, and why it is built that
way. Sessions already signed in are unaffected by every budget except the
in-session one, and OAuth, OIDC and SAML sign-in are unaffected by all of them.

**Passwords** (`ACCOUNT_SIGNIN_RATE_LIMIT`): spent by anyone who knows the
email.

- Blocks: password sign-in and sign-up for that email, in the app and on
  published boards, from every address.
- Still works: magic-code sign-in, OAuth, OIDC and SAML, and sessions already
  signed in. God Mode is not affected.
- Recovery: wait for the attempts to age out, or
  `clear_signin_budget <email> --scope account`. A password reset does not end
  this lockout: the new password is refused the same way until the budget
  recovers.
- Decision: one email's guessing rate is bounded wherever the attempts come
  from. Passwords and magic codes have separate budgets, so one outside party
  cannot close both.

**Magic codes** (`ACCOUNT_MAGIC_RATE_LIMIT`): spent by anyone who knows the
email.

- Blocks: requesting and using magic codes for that email, in the app and on
  published boards.
- Still works: password sign-in, OAuth, OIDC and SAML.
- Recovery: wait, or `clear_signin_budget <email> --scope magic`.
- Decision: the per-code caps allow many checks over the hour, and this budget
  bounds them. It is separate from the password budget for the same reason as
  above.

**God Mode** (`ADMIN_SIGNIN_RATE_LIMIT`): spent by anyone who can reach the
console sign-in and knows an administrator's email.

- Blocks: God Mode sign-in for that email.
- Still works: sign-in to the app (the app never spends or checks this
  budget), and console sessions already signed in.
- Recovery: `clear_signin_budget <email> --scope admin`, together with the
  network restriction below.
- Decision: the console holds instance-wide settings, so its guessing rate is
  the lowest. Its own budget means a lockout of the app cannot lock the
  console.

**Forgotten password** (`ACCOUNT_RESET_RATE_LIMIT`): spent by anyone who knows
the email.

- Blocks: requesting further reset emails for that address.
- What the spending does: every allowed request, including one made by someone
  else, mails a reset link to the account's own inbox when the account can
  receive one (see "Forgotten-password requests" above). Each link stays valid for
  one hour (`PASSWORD_RESET_TIMEOUT`, 3600 seconds), or until the password
  changes.
- Still works: every way of signing in.
- Recovery: a refused account holder should use the latest reset email already
  in the inbox. It is the link with the most time left, and it works whoever
  asked for it. The budget otherwise recovers as requests age out, or with
  `clear_signin_budget <email> --scope reset`.
- Decision: the budget bounds the mail one inbox can be sent and the reset links
  in circulation for it. Someone else who spends it cannot read the links it
  sends.

**In-session password** (`SESSION_PASSWORD_RATE_LIMIT`): spent only from a
signed-in session of the account, by its holder or by whoever has taken one of
its sessions.

- Blocks: password change, adding or removing an email encryption key, and the
  God Mode account-linking and identity-import confirmations for that account.
- Still works: everything else in the session, signing in, and the reset link.
- Recovery: reset the password with a reset link. The link is not limited by
  this budget, and the new password ends every other session of the account,
  the one spending the budget included. The budget also recovers as attempts
  age out, or with `clear_signin_budget <email> --scope session` (or
  `--user-id <id>`).
- Decision: a taken session can try the current password no faster than the
  sign-in form allows, and the holder's way out does not depend on this
  budget.

**Reset-link submissions** (`PASSWORD_RESET_RATE_LIMIT`): per client address,
spent by anyone sharing that address.

- Blocks: setting a password from a reset link from that address for the rest
  of the window.
- Still works: the same link from another address, or after the window.
- Recovery: one window (a minute with the default).
- Decision: reset links cannot be guessed, so this is defence in depth. It has
  its own scope so that it never touches the sign-in limit.

### No exemption for a known device

Hangar does not let a browser that signed in before bypass a spent budget:

- The exemption would be a bearer credential. Whoever copies it gets past the
  budget, so it would need its own budget, and the budgets are what it exists
  to bypass.
- It would have to be bound to the account, and revoked when the password
  changes or the sessions end. Every sign-in surface would have to issue and
  honour it the same way: password, magic code, OAuth, OIDC, SAML, published
  boards and God Mode.
- A browser without it is still locked out: a new device, cleared cookies, or a
  private window. So it would not replace the recovery paths above.
- The cases it would help have another way in. Magic codes still work while
  the password budget is spent, the reset link works while the in-session
  budget is spent, and the command clears any budget.

### How long a refusal lasts

A refusal lasts as long as someone keeps spending the budget, not one window.
A window only ends after the attempts in it age out, and someone who sends a
new attempt as each one ages out keeps the budget spent indefinitely.

The God Mode budget is the costly one: anyone who can reach the God Mode
sign-in and knows an administrator's email can keep the console's sign-in
refused for as long as they keep trying. Clearing the budget (below) gives only
temporary relief: it lasts until the next attempts spend it again.

The lasting fix is to keep untrusted clients from reaching the God Mode sign-in
at all. Hangar has no built-in address allowlist for it: the bundled proxy
(Caddy) and the Helm chart's Ingress and Gateway routes forward `/god-mode/` and
`/api/` to anyone who can reach the site. Restrict them in the proxy, load
balancer or firewall you run in front of Hangar, allowing only the networks your
administrators use, for these paths:

- `/god-mode/` (the console itself);
- `/api/instances/admins/` (its sign-in, sign-up, sign-out and second-factor
  endpoints).

A restriction only holds if a client cannot get around it:

- **Match an address the client cannot set.** Use the TCP peer address of the
  connection the restricting proxy receives (`remote_ip` in Caddy, not
  `client_ip`). Match a forwarded address (`X-Forwarded-For`, `client_ip`) only
  when that proxy accepts forwarded headers solely from the real proxies in
  front of it; for the bundled Caddy that means `TRUSTED_PROXIES` lists exactly
  those proxies, not its default `0.0.0.0/0`.
- **Match the decoded, normalised path.** Apply the rule to the path prefix after
  percent-decoding and normalisation (dot segments and repeated slashes
  resolved), the form the application routes on, so that no other spelling of
  `/god-mode/` or `/api/instances/admins/` reaches the application unmatched.

Requiring a security key for God Mode, which is the default (see
[god-mode-second-factor.md](god-mode-second-factor.md)), limits what a guessed
password is worth, but it does not stop a lockout.

The defaults are set so that a person who mistypes a password several times, or
asks for a few magic codes, stays well inside them, while a sustained guessing
run against one account is reduced to a handful of attempts an hour. Raise a
rate if accounts on your instance are refused in normal use.

## Clearing one email's budgets

Run the command in an API container. It computes the same hash, so it needs the
same `SECRET_KEY` as the API, and deletes only that email's keys:

```sh
python manage.py clear_signin_budget admin@example.com --scope admin
```

`--scope` is `account` (passwords), `magic`, `admin` (God Mode), `reset`
(forgotten password), `session` (in-session password checks) or `all`, the
default. `session` finds the account by its email; give `--user-id <id>`
instead of the email to name the account directly; the command takes one or
the other, not both. `all` also clears the in-session budget when the email
belongs to an account. It refuses to run, with a non-zero exit, when
`SECRET_KEY` is not set in its environment. When it finds no budget it says so
instead of reporting success, naming the kind of input it was given but not its
value: "No budget found for this email under this SECRET_KEY" (either the email
has no spent budget, or the command is not running with the API's
`SECRET_KEY`), or "No budget found for this account id".

```sh
python manage.py clear_signin_budget person@example.com --scope session
python manage.py clear_signin_budget --scope session --user-id 7f2c0d8e-0c1b-4f36-9a51-2b0f6c1d9e43
```

This is the recovery path when an administrator is locked out of God Mode. It
gives temporary relief only; see above for keeping the lockout from coming
back.

## Setting the values

- **Docker Compose and Swarm:** set the variables in `plane.env` and restart.
  Run the command with
  `docker compose exec api python manage.py clear_signin_budget <email>`. See
  [deployments/cli/community/README.md](../deployments/cli/community/README.md).
- **All-in-one image:** the rate variables are read from `/app/plane.env`.
  See [deployments/aio/community/README.md](../deployments/aio/community/README.md).
- **Kubernetes:** the chart sets `NUM_PROXIES` from `application.numProxies`;
  the rate limits use their defaults. Run the command in an API pod. See
  [kubernetes/configuration.md](kubernetes/configuration.md).
