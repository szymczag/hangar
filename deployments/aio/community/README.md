# Hangar Community All-In-One (AIO) Docker Image

The Hangar Community All-In-One Docker image packages all Hangar services into a single container for easy deployment and testing. This image includes web interface, API server, background workers, live server, and more.

## What's Included

The AIO image contains the following services:

- **Proxy** (Port 80, 443): Caddy reverse proxy, the only exposed entry point
- **Web App**: Main Hangar web interface, served as static files by the proxy at `/`
- **Admin**: Instance admin (God mode), served as static files by the proxy at `/god-mode`
- **Space** (internal port 3002): Public project spaces at `/spaces`
- **API Server** (internal port 3004): Backend API at `/api` and `/auth`
- **Live Server** (internal port 3005): Real-time collaboration at `/live`
- **Worker & Beat**: Background task processing
- **Migrator**: Runs database migrations at startup

## Prerequisites

### Required External Services

The AIO image requires these external services to be running:

- **PostgreSQL Database**: For data storage
- **Redis**: For caching and session management
- **RabbitMQ**: For message queuing
- **S3-Compatible Storage**: For file uploads (AWS S3 or MinIO)

### Required Environment Variables

You must provide these environment variables:

#### Core Configuration

- `DOMAIN_NAME`: Your domain name or IP address, with `:port` when the instance is published on a port other than 80 or 443 (e.g. `hangar.example.com:8443`), so `WEB_URL`, redirects and allowed origins keep the port
- `DATABASE_URL`: PostgreSQL connection string. Configure that server to log
  failed statements without their text or row values, which can hold a password
  hash or personal data: `log_min_error_statement = panic` and
  `log_error_verbosity = terse` in `postgresql.conf`, the managed service's
  parameters, or `ALTER SYSTEM SET` followed by `SELECT pg_reload_conf()`.
  To debug a database error, operators may lift `log_min_error_statement` and `log_error_verbosity` temporarily, then restore `panic` and `terse`.
  Turn off just-in-time compilation for the role Hangar connects with, or lists
  and boards of projects with roughly 1,000 work items or more load slower:
  `ALTER ROLE <role> SET jit = off;` needs no superuser rights and applies to new
  connections only, so restart the container and any connection pooler
  afterwards. Do not put the option in `DATABASE_URL`
  (`?options=-c%20jit%3Doff`) behind PgBouncer, which then refuses every
  connection
- `REDIS_URL`: Redis connection string
- `AMQP_URL`: RabbitMQ connection string. Its user must be allowed to configure, write
  and read the queues and exchanges `celery`, `email` and `imports`, from Hangar
  0.9.16 also `external` and `bulk`, and to write to the default exchange
  (`amq.default`). Full rights (`.*`) on a virtual host of Hangar's own are the
  simplest choice, because Celery also uses control queues of its own. Check with
  `rabbitmqctl list_permissions -p <virtual host>`: the three patterns (configure,
  write, read) must match these names. Without the rights to `external` and `bulk`,
  RabbitMQ answers `ACCESS_REFUSED`, and webhooks and exports do not run. From
  0.9.17, and with RabbitMQ 4.2.7, 4.3.1 or later, the log of the worker then
  names every five minutes each of the two queues to which the user has no rights at all.
  Older RabbitMQ releases do not refuse this check. There, the second worker stops at its
  next start with `Unrecoverable error: AccessRefused`, which names the queue. If tasks
  wait in the queue, the first worker advises to start the external worker; that does not
  help until the user has the rights

#### Storage Configuration

- `AWS_REGION`: AWS region (e.g., us-east-1); presigned links, work item export downloads included, are signed for it, also with `AWS_S3_ENDPOINT_URL` set
- `AWS_ACCESS_KEY_ID`: S3 access key
- `AWS_SECRET_ACCESS_KEY`: S3 secret key
- `AWS_S3_BUCKET_NAME`: S3 bucket name
- `AWS_S3_ENDPOINT_URL`: S3 endpoint (optional, defaults to `https://s3.${AWS_REGION}.amazonaws.com`)

## Quick Start

### Basic Usage

```bash
docker run --name plane-aio --rm -it \
    -p 80:80 \
    -e DOMAIN_NAME=your-domain.com \
    -e DATABASE_URL=postgresql://user:pass@host:port/database \
    -e REDIS_URL=redis://host:port \
    -e AMQP_URL=amqp://user:pass@host:port/vhost \
    -e AWS_REGION=us-east-1 \
    -e AWS_ACCESS_KEY_ID=your-access-key \
    -e AWS_SECRET_ACCESS_KEY=your-secret-key \
    -e AWS_S3_BUCKET_NAME=your-bucket \
    -v hangar-aio-data:/app/data \
    ghcr.io/szymczag/hangar-aio:v0.1.0
```

The `stable` tag follows the newest stable release and moves when the next one
is published. For a durable deployment, pin the image to a version or its
verified digest; see
[Verifying release images](../../../README.md#verifying-release-images).

### Example with IP Address

```bash
MYIP=192.168.68.169
docker run --name myaio --rm -it \
    -p 80:80 \
    -e DOMAIN_NAME=${MYIP} \
    -e DATABASE_URL=postgresql://plane:plane@${MYIP}:15432/plane \
    -e REDIS_URL=redis://${MYIP}:16379 \
    -e AMQP_URL=amqp://plane:plane@${MYIP}:15673/plane \
    -e AWS_REGION=us-east-1 \
    -e AWS_ACCESS_KEY_ID=5MV45J9NF5TEFZWYCRAX \
    -e AWS_SECRET_ACCESS_KEY=7xMqAiAHsf2UUjMH+EwICXlyJL9TO30m8leEaDsL \
    -e AWS_S3_BUCKET_NAME=plane-app \
    -e AWS_S3_ENDPOINT_URL=http://${MYIP}:19000 \
    -e FILE_SIZE_LIMIT=10485760 \
    -v hangar-aio-data:/app/data \
    ghcr.io/szymczag/hangar-aio:v0.1.0
```

## Configuration Options

### Optional Environment Variables

#### Network & Protocol

- `SITE_ADDRESS`: Server bind address (default: `:80`). Set it to your domain (e.g. `hangar.example.com`) to have Caddy serve HTTPS on 443 with an automatic certificate.
- `APP_PROTOCOL`: `http` or `https` (default: `http`). Used to build `WEB_URL` from `DOMAIN_NAME`.
- `LIVE_BASE_URL`: Where the API reaches the Live server, which rebuilds the document state of duplicated pages and copied work items (default: `http://localhost:3005`, the Live server inside the container; the path `/live/` is added). Change it only if Live runs elsewhere. Before Hangar 0.9.10 it was unset here and the API skipped that step without an error.

#### Security & Secrets

- `SECRET_KEY`: Django secret key. It signs sessions and encrypts saved instance
  settings, so it must stay the same for the life of the deployment. Generated on
  first boot if not set.
- `LIVE_SERVER_SECRET_KEY`: Live server secret. Generated on first boot if not set.

A value passed with `-e` always wins and is not written to disk. A generated
value is kept in `/app/data/secrets.env` (mode `600`), so **mount a named volume
or a host directory at `/app/data`**, as the examples above do. The image
declares `/app/data` as a volume, but without a mount `docker run --rm` or
recreating the container gives it a new, empty anonymous volume: new keys are
generated, everybody is signed out, and saved instance settings can no longer be
decrypted. Back up `secrets.env` with the database.

Images up to Hangar 0.1.2 kept the generated keys in `/app/plane.env` inside the
container. The first start of a newer image in the same container copies them to
`/app/data/secrets.env`. If you are about to replace such a container, read its
keys first and pass them as `-e SECRET_KEY=...` and `-e LIVE_SERVER_SECRET_KEY=...`
(or write them to `secrets.env` on the new data volume):

```bash
docker exec <old-container> grep -E '^(SECRET_KEY|LIVE_SERVER_SECRET_KEY)=' /app/plane.env
```

- `REDIS_SSL_CERT_REQS`: For a `rediss://` `REDIS_URL`, the Redis server certificate and hostname are verified by default (`required`). Set it to `none` to skip verification.
- `REDIS_SSL_CA_CERTS`: Path inside the container to a CA bundle, for a Redis server whose certificate is issued by a private CA. Mount the file with `-v`, for example `-v /path/to/redis-ca.pem:/certs/redis-ca.pem:ro -e REDIS_SSL_CA_CERTS=/certs/redis-ca.pem`.

#### Content-Security-Policy and Security Headers

Web and God Mode send the same security headers as the web and admin images of
a Compose or Helm installation: the Content-Security-Policy generated from each
build (with `frame-ancestors 'none'`), the Trusted Types policy (report-only by
default), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and
`Referrer-Policy: strict-origin-when-cross-origin` (`strict-origin` on the web
password reset page, `/accounts/reset-password`, whose address carries the
reset link). The container renders them from those images' templates when it
starts and refuses to start if it cannot.
Space sends its own policy and the same `X-Content-Type-Options` and
`Referrer-Policy`, with `X-Frame-Options: SAMEORIGIN` (`DENY` when
`HANGAR_SPACE_FRAME_ANCESTORS` is `'none'`; a published board under an enforced
policy follows that list instead). Only a board's policy carries the list; the
sign-in page and every other space page send `frame-ancestors 'self'`.
`HANGAR_SPACE_FRAME_ANCESTORS` takes `'self'`, `'none'` alone, or
`https://host[:port]` origins separated by spaces (after a `*.` wildcard, only a
domain you control); any other value is logged by space and treated as
`'self'`. A framed board opens sign-in in a new tab, so an embedding page that
sandboxes its frame needs `allow-popups` and `allow-popups-to-escape-sandbox`. Space's static files (`/spaces/assets/*` and the
like) carry `X-Content-Type-Options` and `Referrer-Policy` too. `Strict-Transport-Security` is not sent, Caddy
removes the one space would send; put the container behind a proxy that adds
it if you need it.

Web and God Mode send their hashed build files (`/assets/`, `/god-mode/assets/`)
compressed with gzip and with `Cache-Control: public, max-age=31536000, immutable`;
one that does not exist is a 404. Every other file of theirs, `index.html`
included, is sent with `no-cache`, so a browser picks up a new version on its next
visit. A proxy or CDN in front of the container should keep these headers.

Uploads go straight to object storage, so the origin of
`AWS_S3_PUBLIC_ENDPOINT_URL` (else `AWS_S3_ENDPOINT_URL`), and the bucket's
virtual-hosted subdomain of it, are added to `img-src`, `connect-src` and
`media-src`. The `HANGAR_CSP_*` variables described in
[content-security-policy.md](../../../docs/content-security-policy.md#configuration)
(`HANGAR_CSP_REPORT_ONLY`, `HANGAR_CSP_TRUSTED_TYPES`, extra origins) work here
too; a value with a quote, backslash, backtick or brace stops the container.

#### File Handling

- `FILE_SIZE_LIMIT`: Maximum file upload size in bytes (default: `5242880` = 5MB)

#### API Configuration

- `API_KEY_RATE_LIMIT`: API key rate limit (default: `60/minute`)
- `ANON_RATE_LIMIT`: API requests without a session, per client address
  (default: `30/minute`)
- `INSTANCE_RATE_LIMIT`: a separate budget per client address for what every page
  load reads, the instance information and the maintenance notice (default:
  `300/minute`). It counts signed-in people too. Raise it when the web app
  reports too many requests in normal use, for example in a large office behind
  one address. Neither variable is in `/app/plane.env`, so `-e` applies them. An
  empty value means the default.
- `CELERY_WORKER_CONCURRENCY`: processes of the background worker, which is how
  many tasks (activity, notifications, mail) it runs at the same time. Default: one
  per CPU core the container may use, up to 4; a CPU quota (`--cpus`) does not
  lower it. Up to Hangar 0.9.15 it was one per core of the host.
- `EXTERNAL_WORKER_CONCURRENCY`: the same for the second background worker, which
  does the slow work: webhooks, link titles, Google Calendar, exports, project
  copies and scheduled deletes. Default: one per two CPU cores, from 2 to 4. It
  takes about 250 MB of memory with two processes and 70 MB for each further one.
  Raise it when slow webhook receivers delay other webhooks or exports: fewer webhooks
  run at the same time than up to 0.9.15, also on hosts with 4 cores. A task
  that has waited for six hours moves to the first worker and can delay it.

  Neither variable is in `/app/plane.env`, so `-e` applies them. An empty value
  means the default; anything but a whole number from 1 to 64 keeps that worker
  from starting, and `/app/logs/error/worker.err.log` or
  `/app/logs/error/external-worker.err.log` says so. This image has no mail or
  import worker. After a return to 0.9.15, webhooks and exports that still waited
  for the second worker run six hours after they were queued.

- `ACCOUNT_SIGNIN_RATE_LIMIT`, `ACCOUNT_MAGIC_RATE_LIMIT`, `ADMIN_SIGNIN_RATE_LIMIT`: password, magic-code and God Mode sign-in attempts per submitted email, on top of the per-address `AUTHENTICATION_RATE_LIMIT` (defaults: `20/hour`, `30/hour`, `10/hour`; set them in `/app/plane.env`, see below). A successful sign-in or a password reset does not reset them. To clear one email's budgets, for example an administrator locked out of God Mode, run `python manage.py clear_signin_budget <email> --scope admin` in `/app/backend` inside the container, with the API's environment (`/app/plane.env` and the generated `/app/data/secrets.env`) exported, so it uses the same `SECRET_KEY` and Redis. Clearing is temporary relief while someone keeps trying; to keep a God Mode lockout from returning, allow only your administrators' networks to reach `/god-mode/` and `/api/instances/admins/` in front of the container, matching the TCP peer address (or a forwarded address only when the proxy trusts exactly the real proxies in front of it, as `TRUSTED_PROXIES` does for the bundled Caddy) and the decoded, normalised path prefix. See [docs/sign-in-rate-limits.md](../../../docs/sign-in-rate-limits.md).
- `ACCOUNT_RESET_RATE_LIMIT`, `PASSWORD_RESET_RATE_LIMIT`, `SESSION_PASSWORD_RATE_LIMIT`: forgotten-password requests per submitted email (default `5/hour`; `--scope reset` of `clear_signin_budget` clears it), new passwords set from a reset link per client address (default `10/minute`), and current-password confirmations per signed-in account, such as a password change (default `10/hour`; a reset link is not limited by it and ends the account's other sessions, and `--scope session` clears it). Set them in `/app/plane.env`, like the sign-in budgets.
- `NUM_PROXIES`: HTTP proxies in front of the API that append to
  `X-Forwarded-For` (default: unset). See below.
- `TRUSTED_PROXIES`: address ranges Caddy accepts `X-Forwarded-For` from
  (default: `0.0.0.0/0`).

#### Client IP and rate limiting

Every per-address limit keys on the client address the API reads from
`X-Forwarded-For`: `ANON_RATE_LIMIT` on unauthenticated API requests,
`INSTANCE_RATE_LIMIT` on page loads, `AUTHENTICATION_RATE_LIMIT` on sign-in, sign-up, magic links and password and
email changes, and the God Mode second-factor limits. Inside the container
Caddy is the one proxy in front of the API; what sits in front of the container
depends on you, so `NUM_PROXIES` is unset by default and must be set to match:

- Clients reach the container's port directly, or through a port forward or
  layer-4 load balancer that adds no HTTP headers: `-e NUM_PROXIES=1`.
- One more per HTTP load balancer, reverse proxy or CDN in front of the
  container that appends to `X-Forwarded-For`, for example `-e NUM_PROXIES=2`,
  with its ranges in `TRUSTED_PROXIES` (`-e TRUSTED_PROXIES="private_ranges"`)
  so Caddy keeps the address it forwarded.

Check the value against the address the API records. Sign in from outside your
network, then follow the API's request log, which supervisord writes to
`/app/logs/error/api.err.log` (the API logs to standard error):

```bash
docker exec <container-name> tail -F /app/logs/error/api.err.log | grep --line-buffered '"plane.api.request"'
```

Each request is one JSON line. The `remote_addr` of your requests must be your
own public address, never the address of a proxy, gateway or load balancer.
These lines carry the method, the path without its query string, the status,
the user agent and the user ID, and no secret.

Unset, the whole header is the client identity. Caddy trusts every IPv4 peer by
default and appends to the header the client sent, so a client that varies it
gets a fresh budget with each request and is never limited, sign-in included.
Too low a value keys every client on your proxy's address, so they share one
budget and lock each other out; too high a value takes an entry the client
wrote. `NUM_PROXIES` must be empty or an integer from 0 to 10; anything else
stops the container's API and workers at startup. Neither variable is in
`/app/plane.env`, so `-e` applies them.

`NUM_PROXIES` also decides the address the API records in its request logs,
the API activity log, and session, last sign-in and security key records: the
entry at that position counted from the right (with fewer entries than
`NUM_PROXIES`, the first one). Unset, they record the rightmost entry, the
address Caddy saw. The runner audit trail records the connection's peer
instead. Caddy keeps the `X-Forwarded-For` entries the client sent and
appends its own on the right: only the rightmost entries, one per proxy that
appends, come from your proxies, and everything to their left is what the
client sent. Publish only the container's proxy port, never the API's, so that
every request passes through Caddy. Per-address limits key an IPv6 client on
its /64, so clients in one /64 share a budget; IPv4 clients and recorded
addresses keep the full address. See
[docs/cross-origin-and-client-address.md](../../../docs/cross-origin-and-client-address.md#the-client-address).

#### Cross-origin access

The container serves the web app, published boards, God Mode, live and the API
on one origin, so none of them needs cross-origin access. The start script sets
`CORS_ALLOWED_ORIGINS` to `http://` and `https://` of `DOMAIN_NAME`. Each
comma-separated entry must be an origin, a scheme and host with an optional
port, in the form a browser sends it; a path, a `*` wildcard, `null`, an IPv6
zone ID or an IPv4-mapped IPv6 literal stops the API at startup. Left empty,
the API allows the origin of `WEB_URL` and nothing else; it never allows every
origin. See
[docs/cross-origin-and-client-address.md](../../../docs/cross-origin-and-client-address.md).

Every rate variable (`API_KEY_RATE_LIMIT`, `AUTHENTICATION_RATE_LIMIT` and the
others) takes DRF's `<count>/<period>` format with a count from 1 to 999999; a
malformed value, `0/minute`, `10 /minute`, `+10/minute` or `1_0/minute`
included, stops the API and the workers at startup.

## Port Mapping

The following ports are exposed:

- `80`: Main web interface (HTTP)
- `443`: HTTPS (only when `SITE_ADDRESS` is set to a domain)

## Volume Mounts

### Persistent Volumes

`/app/data` is required for a deployment you keep: it holds the generated
secrets (see [Security & Secrets](#security--secrets)). `/app/logs` is
recommended.

```bash
-v /path/to/logs:/app/logs \
-v /path/to/data:/app/data
```

A host directory mounted at `/app/logs` may start empty: the container creates
`access/` and `error/` in it on every start.

## Building the Image

To build the AIO image yourself:

```bash
cd deployments/aio/community
./build.sh --release=v0.1.0 --image-name=my-hangar-aio
```

`build.sh` prepares the `dist/` directory and prints the `docker build` command to
run next; it does not build the image itself.

Available build options:

- `--release`: Hangar version to build (required)
- `--image-name`: Custom image name (default: `ghcr.io/szymczag/hangar-aio`; the
  `IMAGE_NAME` environment variable sets the same value)

## Troubleshooting

### Logs

All service logs are available in `/app/logs/`:

- Access logs: `/app/logs/access/`
- Error logs: `/app/logs/error/`

### Health Checks

The container runs multiple services managed by Supervisor. Check service status:

```bash
docker exec -it <container-name> supervisorctl status
```

`supervisorctl` talks to supervisord over a unix socket inside the container
(`/run/supervisor/supervisor.sock`, reachable by root only); nothing listens on
a network port for it.

### Stopping the container

supervisord runs as the container's main process, so `docker stop` reaches it
and it stops the services in two steps: first the proxy, the workers and
`live`, which stores the open documents through the still-running API, then
the API and `space`. This normally takes a few seconds. Each service may take up to 30 seconds if it is busy, so allow more
than Docker's default 10-second timeout before it kills the container:

```bash
docker stop -t 60 <container-name>
```

or start it with `docker run --stop-timeout 60 ...`.

### Common Issues

1. **Database Connection Failed**: Ensure PostgreSQL is accessible and credentials are correct
2. **Redis Connection Failed**: Verify Redis server is running and URL is correct
3. **File Upload Issues**: Check S3 credentials and bucket permissions

### Environment Validation

The container will validate required environment variables on startup and display helpful error messages if any are missing.

### Environment variable precedence

At startup the container writes the variables above into `/app/plane.env` and then exports every line of that file. Variables that the start script does not manage (for example `CERT_EMAIL`, `CERT_ACME_CA`, `CERT_ACME_DNS`, `DEBUG`, `GUNICORN_WORKERS`, `API_DATABASE_POOL_SIZE`, `AUTHENTICATION_RATE_LIMIT`, `ACCOUNT_SIGNIN_RATE_LIMIT`, `ACCOUNT_MAGIC_RATE_LIMIT`, `ADMIN_SIGNIN_RATE_LIMIT`, `ACCOUNT_RESET_RATE_LIMIT`, `PASSWORD_RESET_RATE_LIMIT`, `SESSION_PASSWORD_RATE_LIMIT`, `MINIO_ENDPOINT_SSL`, `WEBHOOK_ALLOWED_IPS`, `WEBHOOK_ALLOWED_HOSTS`, `API_BASE_URL`) keep the value from `/app/plane.env`, even if you pass them with `-e`. To change them, mount your own copy of the file: `-v /path/to/plane.env:/app/plane.env`.

## Production Considerations

- Use proper SSL certificates for HTTPS
- Configure proper backup strategies for data
- Monitor resource usage and scale accordingly
- Use external load balancer for high availability
- The API runs `GUNICORN_WORKERS` (default `2`) processes that each keep up to `API_DATABASE_POOL_SIZE` (default `20`, `0` for no reuse) database connections open, so allow it 40 connections on your PostgreSQL, plus those of the workers
- Regularly update to latest versions
- Secure your environment variables and secrets

## Support

For issues and support, see the [Hangar documentation](../../../README.md) or open a [GitHub issue](https://github.com/szymczag/hangar/issues). Report security issues privately through [GitHub security advisories](https://github.com/szymczag/hangar/security/advisories/new).
