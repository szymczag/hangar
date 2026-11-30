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

## Reset links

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
  `Retry-After` equal to the budget's window.
- The count uses the same atomic sliding window as the account budgets. The
  key holds the account id, not the email.
- Password change also keeps its per-address limit (`AUTHENTICATION_RATE_LIMIT`).

The budget recovers as attempts age out; `clear_signin_budget` does not clear
it.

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
- **A refusal looks like the per-address refusal.** The JSON route answers `429`
  with error code `5900` (`RATE_LIMIT_EXCEEDED`) and a `Retry-After` equal to
  the per-address window, whatever the account's history; the form routes
  redirect back to the sign-in page with the same code. The sign-in screens show
  "Please try again later".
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
  are refused alike, and a refused request sends no email.

## The cost: budgets others can spend

Because a budget does not depend on who is asking, anyone who knows an email
address can spend it. While the password budget is spent, password sign-in for
that account is refused from every address; magic codes and God Mode are
unaffected. While the magic-code budget is spent, magic-code sign-in is refused;
passwords still work. While the forgotten-password budget is spent, no reset
email can be requested for that address; sign-in is unaffected. Sessions already signed in are unaffected, and so are
OAuth, OIDC and SAML sign-in.

There is no exemption for a browser that signed in before: a spent budget
refuses every attempt for that email, from every browser, until it recovers or
is cleared.

A refusal lasts as long as someone keeps spending the budget, not one window: a
window only ends after the attempts in it age out, and someone who sends a new
attempt as each one ages out keeps the budget spent indefinitely.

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
(forgotten password) or `all`, the default. It refuses to run, with a non-zero exit, when `SECRET_KEY` is not set
in its environment. When it finds no budget for the email it says so ("No
budget found for this email under this SECRET_KEY") instead of reporting
success: either the email has no spent budget, or the command is not running
with the API's `SECRET_KEY`.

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
