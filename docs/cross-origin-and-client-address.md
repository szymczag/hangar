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
  dropped, so the stored value is exactly what a browser sends in `Origin`.
- Any other entry stops the API, the migrator and the workers at startup with
  `CORS_ALLOWED_ORIGINS entry <n> is not an origin`: a path
  (`https://hangar.example.com/app`), a query or fragment, user information,
  another scheme, a missing scheme (`hangar.example.com`), `*` anywhere, or
  `null`. An entry with user information is named by its position only.
- Forms a browser would send differently are refused too, rather than
  rewritten: an IPv6 zone ID (`http://[fe80::1%25eth0]`), an IPv4-mapped IPv6
  literal (`http://[::ffff:192.0.2.10]`), and a numeric host that is not plain
  dotted decimal (`http://127.1`, `http://0x7f.0.0.1`, `http://192.0.2.010`).
- **Empty or unset:** the allowed origins are derived from the URLs that serve
  the instance's pages, `WEB_URL`, `APP_BASE_URL`, `ADMIN_BASE_URL` and
  `SPACE_BASE_URL`, each reduced to its origin. `LIVE_BASE_URL` is not used: the
  live server serves no page that calls the API. With none of them set the list
  is empty and no cross-origin request is allowed.
- **Development:** only the development settings (`plane.settings.local`, which
  `apps/api/bin/docker-entrypoint-api-local.sh` runs) allow an origin by
  pattern: with `DEBUG` on (its default) and `CORS_ALLOWED_ORIGINS` empty,
  `http` and `https` on `localhost`, `127.0.0.1` and `[::1]`, on any port. The
  pattern is anchored at both ends (`^...\Z`). The production settings never
  set a pattern, whatever `DEBUG` is. The `apps/api/.env.example` used for
  development lists the dev servers' origins explicitly, which replaces the
  pattern.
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
- **A development setup without the variable** keeps working for front ends
  on `localhost` under `plane.settings.local` with `DEBUG` on. One on another
  host name, or one that runs the production settings with `DEBUG=1`, must list
  its origins.
- **An instance whose front end is served from `LIVE_BASE_URL`'s origin only**
  (no bundled deployment does this) must list that origin.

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
- the cap on logged Content-Security-Policy reports (30 a minute per client);
- every DRF throttle's per-address key, DRF's own anonymous throttle included.

The last two are per-address budgets and key an IPv6 client on its network
prefix rather than its full address; see [IPv6 budgets](#ipv6-budgets).

The Hangar Runner audit trail is the exception: its append-only `source_ip`
keeps the TCP peer (`REMOTE_ADDR`), an address no request header can change.
The address read from the header is logged next to it (`runner audit request`
in `plane.api`, with the same `request_id`), so the two can be joined.

### Which entry is used

`X-Forwarded-For` is a list each proxy appends to. `NUM_PROXIES` says how many
HTTP proxies between the client and the API append to it, and the API takes the
entry at that position counted from the right; see
[sign-in-rate-limits.md](sign-in-rate-limits.md) for choosing the value.

| `NUM_PROXIES` | Address used                                                                    |
| ------------- | ------------------------------------------------------------------------------- |
| `0`           | The TCP peer (`REMOTE_ADDR`); the header is ignored                             |
| `N` (1-10)    | The entry `N` places from the right; with fewer than `N` entries, the first one |
| unset         | Recorded address: the rightmost entry. Throttles: the whole header, as DRF does |

- With `N` equal to the number of proxies that append, the selected entry is the
  one the outermost of them wrote. With fewer entries in the header than `N`,
  the first entry is used, as DRF does, and that entry may be one the client
  wrote: `N` must match the chain.
- With `NUM_PROXIES` unset, the **recorded address** (logs and records above)
  is the rightmost entry, the one the proxy nearest the API appended. Behind
  the bundled proxy alone that is the client; behind more proxies it is a
  proxy's address.
- With `NUM_PROXIES` unset, the **per-address throttles** keep DRF's key, the
  whole header. A default proxy count would key every client behind an
  unexpected extra proxy on that proxy and lock them out of sign-in together,
  so none is assumed; production logs a `SECURITY:` warning at startup instead.

### Deployment requirement

A proxy that appends keeps the entries it received and adds the address of the
connection it received on the right. Only the rightmost entries, one per proxy
that appends, come from your infrastructure; every entry to their left is what
the client sent. The bundled Caddy (`trusted_proxies 0.0.0.0/0` by default)
works this way: it passes on the header the client sent and appends to it.

- With `NUM_PROXIES` equal to the number of proxies that append, the selected
  entry is the leftmost of the entries they wrote, so the recorded address
  (`last_login_ip`, `last_used_ip` and the rest) is not one the client chose.
- Everything further left is client input and is never selected while
  `NUM_PROXIES` matches the chain.
- The API port must be reachable only through a proxy that appends (the
  bundled Caddy, the chart's Ingress or Gateway). A client that can reach the
  API port directly writes the whole header itself and can set any of these
  addresses; the runner audit trail's `source_ip` is the only one it cannot.

### Addresses that are not plain

- An entry may carry a port, `203.0.113.7:443` or `[2001:db8::1]:443`; the
  address is taken from it. A port is 1 to 65535, and brackets enclose only an
  IPv6 address: `[203.0.113.7]`, `203.0.113.7:0` and `[2001:db8::1]:99999` are
  not addresses.
- A client address is a plain IPv4 or IPv6 address: an IPv6 scope ID
  (`fe80::1%eth0`) is dropped and an IPv4-mapped IPv6 address
  (`::ffff:203.0.113.7`) is recorded as IPv4. An address is at most 39
  characters, within every column that stores one.
- When the selected entry is still not an address (empty, a host name,
  `unknown`):
  - the **recorded address** falls back to the TCP peer, and is empty when that
    is not valid either; the request is never refused for it;
  - a **throttle** keys on the trimmed entry itself (at most 64 characters),
    never on the TCP peer. Behind a proxy the peer is the proxy, and keying on
    it would put every client in one bucket.
- When `X-Forwarded-For` is present but its readable part (see
  [Long values](#long-values)) is empty or only whitespace, whatever
  `NUM_PROXIES` is unless it is `0`, a throttle keys on the fixed key `xff:`,
  never on the TCP peer; the recorded address falls back to the TCP peer.

`NUM_PROXIES` must be empty or an integer from 0 to 10; anything else stops
startup.

### Long values

- Only the rightmost 2,827 characters of `X-Forwarded-For` are read: eleven
  entries of up to 256 characters each, enough for every entry `NUM_PROXIES`
  can select. Proxies append on the right, so the cut never drops an entry a
  proxy wrote. With `NUM_PROXIES` unset, the throttle key is built from that
  part of the header.
- An entry longer than 256 characters is not an address. A throttle keying on
  an entry that is not an address cuts it to 256 characters before removing
  whitespace and unprintable characters, then keeps at most 64.

### IPv6 budgets

The per-address budgets, every DRF throttle and the Content-Security-Policy
report cap, key a client by:

- **IPv4:** its address. An IPv4-mapped IPv6 address (`::ffff:203.0.113.7`)
  counts as IPv4.
- **IPv6:** its network prefix, `THROTTLE_IPV6_PREFIX` bits long (default
  `64`), written as `2001:db8:1:2::/64`. A scope ID is dropped first. One
  client usually holds a whole /64, so every address in it shares one budget.
- **Teredo (`2001::/32`):** all 128 bits, written as `<address>/128`, whatever
  `THROTTLE_IPV6_PREFIX` is. The upper 64 bits of a Teredo address name the
  Teredo server, which all of its clients share.
- **An entry that is not an address:** unchanged, the trimmed entry itself.
- **`NUM_PROXIES` unset:** the throttle key is still DRF's whole-header key,
  which no prefix applies to. The prefix applies to the peer address used when
  there is no header.

`THROTTLE_IPV6_PREFIX` must be empty or an integer from 48 to 128; anything
else stops the API, the migrator and the workers at startup. Every bit below
64 widens the set of users one client can lock out: at `48`, one client's
failed sign-ins spend the budget of every address in a /48, often a whole
site. A longer prefix is the safe direction; `128` keys each IPv6 address on
its own, at the cost of letting a client that holds a /64 rotate addresses.

The API reads it from its environment. How each bundled deployment sets it:

- **Docker Compose and Docker Swarm** (`deployments/cli/community`): cannot
  set it. The Compose file passes the API an explicit list of variables, and
  this is not one of them, so a line in `plane.env` has no effect; the API
  uses `64`.
- **All-in-one image:** `-e THROTTLE_IPV6_PREFIX=<n>` on the container, or a
  `THROTTLE_IPV6_PREFIX=<n>` line in `/app/plane.env`. The start script
  exports `plane.env`, and the API inherits the container's environment.
- **Helm chart:** cannot set it. The chart has no value for it and the API
  reads its settings from the chart's ConfigMap, so the API uses `64`.

Recorded addresses
(logs, `last_login_ip`, `last_used_ip`, the API activity log, the session
record) always keep the full address. The per-account sign-in budgets do not
depend on the address and are not affected.

### Upgrading

- Logs and records used to hold the first entry of `X-Forwarded-For`. They now
  hold the entry `NUM_PROXIES` selects, or the rightmost one when it is unset,
  so behind the bundled proxy alone they still show the client, and behind
  more proxies without `NUM_PROXIES` they show the nearest of those proxies.
  Set `NUM_PROXIES` to match the proxy chain to record client addresses.
  Addresses already stored are not changed.
- The runner audit trail keeps recording the TCP peer, as before.
- The Content-Security-Policy report cap was keyed on the TCP peer, which
  behind a proxy made it one cap for everyone. It is now per client address.
  It does not use the throttle key, which with `NUM_PROXIES` unset is a header a
  client could vary to lift the cap.
- **IPv6 clients in one /64 now share a per-address budget.** Every throttle
  and the Content-Security-Policy report cap used to key an IPv6 client on its
  full address. They now key it on its /64 (`THROTTLE_IPV6_PREFIX`; Teredo
  addresses on all 128 bits), so
  clients behind one IPv6 /64, for example the users of one office network,
  spend one budget together. Raise the rate or set a longer prefix if that
  is too tight; `128` restores per-address keys. IPv4 clients keep their
  per-address keys. Recorded addresses keep the full address and are otherwise
  unchanged, except for the entries in the next item.
- An entry with brackets around an IPv4 address (`[203.0.113.7]`,
  `[203.0.113.7]:443`), or with a port of 0 or above 65535 (`203.0.113.7:0`,
  `[2001:db8::1]:65536`), used to be read as an address. It is now not an
  address: the recorded address falls back to the TCP peer and a throttle keys
  on `xff:` and the entry.
- A present `X-Forwarded-For` whose readable part is empty or only whitespace
  used to key a throttle on the TCP peer. It now keys on `xff:`; with
  `NUM_PROXIES` at `0` the header is still ignored.
- `THROTTLE_IPV6_PREFIX` is new; unset, it is `64`.
