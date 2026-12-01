# Cross-origin access and the client address

Two API settings decide whom the API believes about where a request comes from:
`CORS_ALLOWED_ORIGINS`, which browser origins other than the instance's own may
call the API with the user's cookies, and `NUM_PROXIES`, which entry of
`X-Forwarded-For` is the client's address.

## Cross-origin requests (CORS)

### The rules

- The API always sends credentials (cookies) cross-origin, so an origin is only
  ever allowed by name. It never allows every origin, a `*` wildcard or the
  opaque `null` origin.
- `CORS_ALLOWED_ORIGINS` is a comma-separated list of origins. Each entry is an
  `http` or `https` scheme and a host, with an optional port:
  `https://hangar.example.com`, `http://localhost:3000`,
  `http://[2001:db8::1]:8080`. A trailing `/` is accepted and dropped; scheme and
  host are lowercased and a default port (`:80` for http, `:443` for https) is
  dropped, as browsers send them.
- Any other entry stops the API, the migrator and the workers at startup with
  `CORS_ALLOWED_ORIGINS entry <n> is not an origin`: a path
  (`https://hangar.example.com/app`), a query or fragment, user information,
  another scheme, a missing scheme (`hangar.example.com`), `*` anywhere, or
  `null`. An entry with user information is named by its position only.
- **Empty or unset:** the allowed origins are derived from the instance's own
  URLs, `WEB_URL`, `APP_BASE_URL`, `ADMIN_BASE_URL`, `SPACE_BASE_URL` and
  `LIVE_BASE_URL`, each reduced to its origin. With none of them set the list is
  empty and no cross-origin request is allowed.
- **Development:** with `DEBUG` on and `CORS_ALLOWED_ORIGINS` empty, `http` and
  `https` on `localhost`, `127.0.0.1` and `[::1]` are also allowed, on any port.
  `plane.settings.production` applies this only when `DEBUG=1`. The
  `apps/api/.env.example` used for development lists the dev servers' origins
  explicitly, which replaces this rule.
- `Retry-After` stays readable cross-origin (`CORS_EXPOSE_HEADERS`); the web app
  reads it on a `429` from the upload budget.

### Which deployments need it

None of the bundled ones. Docker Compose (`apps/proxy/Caddyfile.ce`), Docker
Swarm (the same Compose file), the all-in-one image
(`apps/proxy/Caddyfile.aio.ce`) and the Helm chart (one Ingress or Gateway host)
serve the web app, published boards (`/spaces/`), God Mode (`/god-mode/`), the
live server (`/live/`) and the API (`/api/`, `/auth/`) on one origin, and the
front-end images call the API with relative URLs. Their requests are
same-origin, and CORS does not apply to them.

The bundled deployments still set `CORS_ALLOWED_ORIGINS` to their public origin
(Compose and Swarm: `http://${APP_DOMAIN}`; all-in-one: `http://` and
`https://` of `DOMAIN_NAME`; Helm: `publicUrl`), so their behaviour does not
change.

Set it yourself only when a browser loads Hangar's front end, or another
application that calls the API with a signed-in user's cookies, from an origin
that is not one of the instance URLs above. Requests that send an API key
(`X-API-Key`) from a server do not involve CORS.

### Relation to CSRF

`CSRF_TRUSTED_ORIGINS` is exactly the validated `CORS_ALLOWED_ORIGINS`. Neither
the origins derived from the instance URLs nor the development `localhost` rule
are added to it. A same-origin request passes Django's CSRF origin check without
it. Cookie-authenticated writes through the API's session authentication must
also come from the request's own origin, an instance URL or one of these
origins (`plane/authentication/session.py`).

The session and CSRF cookies are `Secure` when `WEB_URL` (else `APP_BASE_URL`)
is https, or when every entry of `CORS_ALLOWED_ORIGINS` is https.

### Upgrading

- **An instance that left `CORS_ALLOWED_ORIGINS` empty** used to allow every
  origin with credentials. It now allows only the origins of its own URLs. If a
  front end or browser client on another origin calls the API with cookies, add
  that origin to `CORS_ALLOWED_ORIGINS`.
- **An entry that is not an origin** used to be passed on as written and never
  matched. It now stops startup: remove the path, wildcard or `null`, or add the
  missing scheme.
- **A development setup without the variable and with `DEBUG` on** keeps
  working for front ends on `localhost`. One on another host name must list its
  origin.

The live server (`apps/live`) reads its own `CORS_ALLOWED_ORIGINS`; empty
there matches no origin.

## The client address

The API reads the client's address in one place
(`plane/utils/ip_address.py`), and every user of it agrees:

- request logs (`remote_addr` of `plane.api.request`);
- the API activity log of API-key requests (`APIActivityLog.ip_address`);
- the session's device record at sign-in (`device_info.ip_address`);
- the last sign-in and sign-out address of a user (`last_login_ip`,
  `last_logout_ip`), the app, published boards and God Mode included;
- the last use of a God Mode security key (`last_used_ip`);
- the Hangar Runner audit trail (`source_ip`);
- every DRF throttle's per-address key, DRF's own anonymous throttle included.

`X-Forwarded-For` is a list each proxy appends to, so only its right end is
written by infrastructure. `NUM_PROXIES` says how many HTTP proxies between the
client and the API append to it; see
[sign-in-rate-limits.md](sign-in-rate-limits.md) for choosing the value.

| `NUM_PROXIES` | Address used                                                                 |
| ------------- | ---------------------------------------------------------------------------- |
| `0`           | The TCP peer (`REMOTE_ADDR`); the header is ignored                          |
| `N` (1-10)    | The entry `N` places from the end, the one the outermost trusted proxy wrote |
| unset         | Recorded address: the last entry. Throttles: the whole header, as DRF does   |

With `NUM_PROXIES` unset:

- The **recorded address** (logs and records above) is the last entry, the one
  the proxy nearest the API wrote. Behind the bundled proxy alone that is the
  client; behind more proxies it is a proxy's address. It is never an entry to
  the left of what that proxy wrote, so a client cannot choose it through the
  header.
- The **per-address throttles** keep DRF's key, the whole header. A default
  proxy count would key every client behind an unexpected extra proxy on that
  proxy and lock them out of sign-in together, so none is assumed; production
  logs a `SECURITY:` warning at startup instead.

The first entry of the header is never used: it is whatever the client sent.

An entry that is not an IP address (empty, a host name, `unknown`, an address
with a port) falls back to the TCP peer. When no address is valid at all, logs
and records hold an empty value and the runner audit trail none; the request is
never refused for it.

A value too high for the real chain reads an entry the client wrote, so the
client chooses its address again; too low reads a proxy's address.
`NUM_PROXIES` must be empty or an integer from 0 to 10; anything else stops
startup.

### Upgrading

Logs and records used to hold the first entry of `X-Forwarded-For`. They now
hold the entry `NUM_PROXIES` selects, or the last one when it is unset, so
behind the bundled proxy alone they still show the client, and behind more
proxies without `NUM_PROXIES` they show the nearest of those proxies. Set
`NUM_PROXIES` to match the proxy chain to record client addresses. Addresses
already stored are not changed.
