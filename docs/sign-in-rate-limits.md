# Sign-in rate limits

Hangar limits password and magic-code sign-in in two independent ways. A request
has to pass both.

| Limit       | Variable                    | Default     | Keyed on                     |
| ----------- | --------------------------- | ----------- | ---------------------------- |
| Per address | `AUTHENTICATION_RATE_LIMIT` | `10/minute` | The client address           |
| Per account | `ACCOUNT_SIGNIN_RATE_LIMIT` | `20/hour`   | The submitted email (hashed) |

Both take DRF's `<count>/<period>` format, where the period is `second`,
`minute`, `hour` or `day` (or any word starting with `s`, `m`, `h` or `d`). A
malformed `ACCOUNT_SIGNIN_RATE_LIMIT`, such as `0/hour` or `unlimited`, stops the
API at startup and names the variable.

## Why there are two

The per-address limit keys on the client address. The API reads that address
from `X-Forwarded-For`, and how much of that header it trusts is set by
`NUM_PROXIES`. When `NUM_PROXIES` is unset, the API uses the whole header,
part of which the client writes. A client can then present a different address
on each request and is no longer bounded by the per-address limit.

The per-account limit does not depend on the address. It bounds how many
attempts can be made against one email address in a window, wherever the
attempts come from.

Set `NUM_PROXIES` to the number of HTTP proxies between the client and the API
that append to `X-Forwarded-For`. With the bundled proxy alone this is `1`; add
one for each load balancer or CDN in front of it. In Kubernetes the value is
`application.numProxies`. A value that is too low keys every client on the
nearest proxy's address, so everyone shares one per-address budget. Hangar does
not pick a default because the right number depends on the deployment.

When the production settings load without a valid `NUM_PROXIES`, the API logs a
`SECURITY:` warning at startup that names this exposure and points here.
Nothing else changes: the warning is informational.

## Which routes are covered

The per-account limit applies to every route that checks a password or a magic
code, or that issues a code or creates an account for a submitted email:

- password sign-in and sign-up, in the app and on published boards (spaces);
- magic-code generation, sign-in and sign-up, in the app and on published
  boards;
- God Mode sign-in, and the God Mode first-administrator sign-up.

All of them share one budget per email. Three password attempts in the app and
two magic codes requested on a board spend five units of the same budget.

These routes are not covered, because they do not take a password or code for
an email from an anonymous caller: the email check that decides which sign-in
form to show, forgotten-password and reset-password links, OAuth, OIDC and SAML
sign-in (the identity provider checks the credentials), the God Mode
second-factor steps (they have their own limits), and password and email
changes, which need a signed-in session.

## How the per-account limit behaves

- **The email is normalised.** Surrounding whitespace is removed and the address
  is lowercased, the same way the sign-in forms compare it. ` User@Example.com`
  and `user@example.com` share one budget.
- **No email is stored in the cache.** The cache key is an HMAC-SHA256 of the
  normalised email under the instance `SECRET_KEY`. Rotating `SECRET_KEY` starts
  every budget afresh.
- **Every attempt counts, before the credential check.** The unit is spent
  before the account is looked up and before the password or code is checked.
  A refused attempt never reaches either.
- **Unknown emails count the same as known ones.** An email that has no account
  spends budget exactly as one that has, and is refused at the same point. The
  limit itself therefore says nothing about whether an account exists.
- **A refusal looks like the per-address refusal.** The JSON routes answer
  `429` with error code `5900` (`RATE_LIMIT_EXCEEDED`); the form routes redirect
  back to the sign-in page with the same code. The sign-in screens show
  "Please try again later".
- **A request the per-address limit refuses spends nothing of the account
  budget.** One the account budget refuses has still spent its per-address unit.
- **A successful sign-in does not clear the budget.** Clearing it would let
  someone who knows one valid credential for an account reset the counter and
  keep guessing against it. The budget recovers on its own as attempts age out
  of the window.

## The cost: a budget others can spend

Because the per-account budget does not depend on who is asking, anyone who
knows an email address can spend that account's budget. While it is spent,
password and magic-code sign-in for that account is refused for up to one
window, from every address. Sessions already signed in are unaffected, and so
are OAuth, OIDC and SAML sign-in.

The default (twenty attempts an hour) is set so that a person who mistypes a
password several times, or asks for a few magic codes, stays well inside it,
while a sustained guessing run against one account is reduced to a handful of
attempts an hour. Raise `ACCOUNT_SIGNIN_RATE_LIMIT` if accounts on your instance
are refused in normal use. Every budget is kept in the cache (Valkey/Redis)
under keys starting with `throttle_account_signin_`; deleting those keys clears
all per-account budgets at once.

## Setting the values

- **Docker Compose and Swarm:** set the variables in `plane.env` and restart.
  See [deployments/cli/community/README.md](../deployments/cli/community/README.md).
- **All-in-one image:** both rate variables are read from `/app/plane.env`.
  See [deployments/aio/community/README.md](../deployments/aio/community/README.md).
- **Kubernetes:** the chart sets `NUM_PROXIES` from `application.numProxies`;
  the rate limits use their defaults. See
  [kubernetes/configuration.md](kubernetes/configuration.md).
