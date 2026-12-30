# Self Hosting

In this guide, we will walk you through the process of setting up a self-hosted environment. Self-hosting allows you to have full control over your applications and data. It's a great way to ensure privacy, control, and customization.

We will cover two main options for setting up your self-hosted environment: using a cloud server or using your desktop. For the cloud server, we will use an AWS EC2 instance. For the desktop, we will use Docker to create a local environment.

Let's get started!

## Setting up Docker Environment

<details>
  <summary>Option 1 - Using Cloud Server</summary>
  <p>Best way to start is to create EC2 machine on AWS. It must have minimum of 2vCPU and 4GB RAM.</p>
  <p>Run the below command to install docker engine.</p>

`curl -fsSL https://get.docker.com | sh -`

</details>

---

<details>
  <summary>Option 2 - Using Desktop</summary>

#### For Mac

  <ol>
    <li> Download Docker Desktop for Mac from the <a href="https://docs.docker.com/desktop/setup/install/mac-install/" target="_blank">Docker docs</a>. </li>
    <li> Double-click the downloaded `.dmg` file and drag the Docker app icon to the Applications folder. </li>
    <li>Open Docker Desktop from the Applications folder. You might be asked to provide your system password to install additional software.</li>
  </ol>

#### For Windows:

  <ol>
    <li>Download Docker Desktop for Windows from the <a href="https://docs.docker.com/desktop/setup/install/windows-install/" target="_blank">Docker docs</a>.</li>
    <li>Run the installer and follow the instructions. You might be asked to enable Hyper-V and "Containers" Windows features.</li>
    <li>Open Docker Desktop. You might be asked to log out and log back in, or restart your machine, for changes to take effect.</li>
  </ol>

After installation, you can verify the installation by opening a terminal (Command Prompt on Windows, Terminal app on Mac) and running the command `docker --version`. This should display the installed version of Docker.

</details>

---

## Installing Hangar

Installing Hangar is a very easy and minimal step process.

### Prerequisite

- Docker installed and running
- OS with bash scripting enabled (Ubuntu, Linux AMI, macos). Windows systems need to have [gitbash](https://git-scm.com/download/win)
- User context used must have access to docker services. In most cases, use sudo su to switch as root user
- Use the terminal (or gitbash) window to run all the future steps
- **TLS, unless you are installing on localhost.** The God Mode admin console
  requires a security key, and browsers only allow that in a secure context, so
  an instance reachable over `http://` on any other host cannot sign in to the
  console at all. Set `SITE_ADDRESS` and `CERT_EMAIL` in `variables.env` for
  automatic certificates. Setting `ADMIN_WEBAUTHN_REQUIRED=0` exists to recover
  an instance nobody can sign in to; it is not a supported way to run the
  console permanently.

### Downloading Latest Release

Download the script from the newest release on the
[Releases page](https://github.com/szymczag/hangar/releases); the commands below
use `hangar-v0.9.22`. Whichever copy you run, `install` and `upgrade` look
up the release themselves and fetch that release's compose file and settings,
but never a newer copy of the script itself. A script from a release after
hangar-v0.3.0 knows its own release and refuses to install or upgrade to a newer
one: see [Upgrading Hangar Version](#upgrading-hangar-version).
They take the newest stable release, and the newest pre-release only while no
stable release has been published, so a release candidate never replaces a
stable install. GitHub's `releases/latest` links resolve only once a stable
release exists, because they skip pre-releases.

```
mkdir plane-selfhost

cd plane-selfhost
```

#### For _Docker Compose_ based setup

```
curl -fsSL -o setup.sh https://github.com/szymczag/hangar/releases/download/hangar-v0.9.22/setup.sh

chmod +x setup.sh
```

#### For _Docker Swarm_ based setup

```
curl -fsSL -o setup.sh https://github.com/szymczag/hangar/releases/download/hangar-v0.9.22/swarm.sh

chmod +x setup.sh
```

#### How `setup.sh` verifies what it downloads

`setup.sh` is the one file you download yourself, so check it before you run
it the way [Verifying release assets](../../../README.md#verifying-release-assets)
describes. From then on, `install` and `upgrade` (and `swarm.sh` deploy and
upgrade) check every file they fetch from the release before it replaces
anything in `plane-app`:

1. They download `docker-compose.yml`, `variables.env` and, for Compose,
   `migrate-object-storage.sh` from the release `hangar-vX.Y.Z` into a scratch
   directory inside `plane-app`, and print the release and URL they use.
2. They download the release's `SHA256SUMS`. If [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/)
   is installed, they also download `SHA256SUMS.sigstore.json` and run
   `cosign verify-blob` with the certificate identity
   `https://github.com/szymczag/hangar/.github/workflows/build-branch.yml@refs/tags/hangar-vX.Y.Z`
   and the issuer `https://token.actions.githubusercontent.com`. The identity
   is written in the script, not read from any downloaded file.
3. They compare each downloaded file with `SHA256SUMS` (`sha256sum`, or
   `shasum -a 256` on macOS).

Only when every check passes are the files moved into `plane-app`; otherwise
the script stops with `ERROR: ...` and `Nothing in .../plane-app has been
changed`, leaving the running deployment and its files as they were.
`setup.sh upgrade` downloads and checks the new release before it stops the
services, so an upgrade whose files do not verify leaves Hangar running.

| Situation                                                  | Default                          | `HANGAR_REQUIRE_SIGNATURE=1` |
| ---------------------------------------------------------- | -------------------------------- | ---------------------------- |
| Signature and checksums verify                             | installs                         | installs                     |
| A file does not match `SHA256SUMS`, or is not listed in it | stops                            | stops                        |
| Cosign installed, and the signature fails or is missing    | stops                            | stops                        |
| Cosign is not installed                                    | checksums only, with a `WARNING` | stops                        |
| Release up to `hangar-v0.1.0` (no `SHA256SUMS`)            | installs with a `WARNING`        | stops                        |
| Newer release without `SHA256SUMS`                         | stops                            | stops                        |
| Release cannot be downloaded, `BRANCH` not set             | stops                            | stops                        |
| Release cannot be downloaded, `BRANCH` set                 | branch files, with a `WARNING`   | stops                        |
| `HANGAR_INSTALL_SOURCE_DIR` set                            | that directory's files           | stops                        |

Without Cosign, matching checksums only show that the files agree with a list
downloaded from the same place; Cosign shows that the release workflow
published that list. Install it, and set `HANGAR_REQUIRE_SIGNATURE=1` (for example `HANGAR_REQUIRE_SIGNATURE=1
./setup.sh upgrade`) to refuse anything less.

Earlier versions of the script quietly took the files from the `preview`
branch whenever the release download failed. Now a failed release download is
an error, and the branch is used only when you name it with `BRANCH=<branch>`;
those files are not verified.

#### Building the images locally

Hangar publishes images for `linux/amd64`. On another architecture, `install`
offers to build them on the host instead (it refuses under `--yes`). It clones
the source of the release being installed (the `hangar-vX.Y.Z` tag, or the
branch named in `BRANCH`), builds `myplane/hangar-<image>:local` with
`deployments/cli/community/build.yml`, and sets `CUSTOM_BUILD=true`,
`DOCKERHUB_USER=myplane` and `APP_RELEASE=local` in `plane.env`.

The release's `docker-compose.yaml` names each Hangar image by digest, so
`setup.sh` leaves that verified file as it is and writes
`plane-app/docker-compose.override.yaml`, which points every Hangar service at
the local image with `pull_policy: never`. `setup.sh start`, `stop`,
`restart`, `logs` and `backup` pass both files to Compose; so does a plain
`docker compose` run inside `plane-app`, which loads the override by name. An
install or upgrade that pulls the published images removes the override.

---

### Proceed with setup

Above steps will set you ready to install and start plane services.

Lets get started by running the `./setup.sh` command.

This will prompt you with the below options.

#### Docker Compose

```bash
Select an Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 1
```

For the 1st time setup, type "1" as action input.

This will create a folder `plane-app` and will download 2 files inside that

- `docker-compose.yaml`
- `plane.env`

On a new install the script then asks one question about what sits in front of Hangar:

```bash
How many HTTP reverse proxies, load balancers or CDNs sit in front of Hangar?
Count each one that forwards HTTP and appends to X-Forwarded-For. Do not count
Hangar's own proxy, a port forward or a layer-4 load balancer.
Proxies in front of Hangar [0]:
```

Answer with a whole number from 0 to 9; anything else is asked again, and Enter takes `0`. The script writes your answer plus one, for Hangar's own proxy, to `NUM_PROXIES` in `plane.env`, as [Client IP and rate limiting behind proxies](#client-ip-and-rate-limiting-behind-proxies) explains. It asks only while `plane.env` does not exist yet: it never asks on an upgrade or a repeated install, and never changes a value `plane.env` already has. With `--yes` (or `HANGAR_ASSUME_YES=1`), or with nothing to read on standard input, it does not ask, leaves `NUM_PROXIES` empty and prints a notice; set it in `plane.env` before you start the services.

Once the services run, check the answer against the address the API records. Sign in from outside your network, then run `./setup.sh logs api`: each request is one JSON line, and its `remote_addr` must be your own public address, never the address of a proxy, gateway or load balancer. These lines carry the method, the path without its query string, the status, the user agent and the user ID, and no secret. With `1` or more, two settings are yours to make, and the script reminds you of both:

- **`TRUSTED_PROXIES`** in `plane.env` must list the address ranges of those proxies only (space-separated). It stays `0.0.0.0/0` otherwise, and the bundled proxy then takes forwarded headers from any peer. The script does not set it, because it cannot know the ranges.
- **The bundled proxy must be reachable only through those proxies**, for example with a firewall rule. A client that reaches it directly can write its own `X-Forwarded-For`.

The script exits when the install is done. Review `plane-app/plane.env` (see below), then start the services.

The script also accepts the action as an argument, so you can skip the menu: `./setup.sh install|start|stop|restart|upgrade|logs|backup|migrate-storage|update-script`. `update-script` is not in the menu; it replaces the script itself, as [Upgrading Hangar Version](#upgrading-hangar-version) describes, and does not create `plane-app/` when nothing is installed.

#### Docker Swarm

```bash
Select an Action you want to perform:
   1) Deploy Stack
   2) Remove Stack
   3) View Stack Status
   4) Redeploy Stack
   5) Upgrade
   6) View Logs
   7) Exit

Action [3]: 1
```

Run `docker swarm init` on the manager node first if the node is not part of a swarm yet.

For the 1st time setup, type "1" as action input. The script asks for a stack name (default `plane`), creates a folder `plane-app`, downloads 2 files inside that

- `docker-compose.yml`
- `plane.env`

and deploys the stack with `docker stack deploy` right away. Review `plane-app/plane.env` and use `Redeploy Stack` to apply changes.

---

### Continue with setup - Environment Settings

Before proceeding, we suggest you review the `plane-app/plane.env` file and set the values.
Below are the most import keys you must refer to. _<span style="color: #fcba03">You can use any text editor to edit this file</span>_.

> **Secrets are generated for you.** The template ships `SECRET_KEY`,
> `LIVE_SERVER_SECRET_KEY`, `POSTGRES_PASSWORD` and `RABBITMQ_PASSWORD` empty, and
> `setup.sh` writes random values into `plane.env` on install (with the
> object-storage pair, see [Upgrading](#upgrading-hangar-version)). The API and Live refuse
> to start while `SECRET_KEY` or `LIVE_SERVER_SECRET_KEY` is empty or a value a
> template once shipped, and exit with status 64 saying which.
>
> **Only the owner can read `plane.env` and its copies.** `setup.sh` (Compose and
> Swarm) writes `plane.env`, the `plane.env.bak` and `archive/<timestamp>.env`
> copies an upgrade keeps, and the backup archives with mode `600`, and the
> `archive/` and `backup/` folders with mode `700`, whatever the umask. Releases up
> to and including hangar-v0.2.2 (and the candidate hangar-v0.3.0-rc.1) left those files at the umask's mode, often
> `664` or `644`, so any local user could read every secret in them. The first run
> of a newer `setup.sh`, whatever the action, removes group and other access from
> `plane.env`, `plane.env.bak`, `archive/*.env`, `archive/` and `backup/`, and prints
> one `NOTICE: restricted to the owner, ...` line naming what it changed. Run
> `setup.sh` and `restore.sh` as the user that owns `plane-app/`, or as root. If
> those files were readable on a shared host, treat the secrets in them as exposed
> and rotate them ([Rotating the database and RabbitMQ passwords](#rotating-the-database-and-rabbitmq-passwords)).
>
> `DATABASE_URL` and `AMQP_URL` stay empty: the API connects with the `POSTGRES_*`
> and `RABBITMQ_*` settings, which are what the bundled database and broker were
> created with. Set a URL only for an external database or broker; it then wins,
> and a password inside it must be URL-encoded. Keep `RABBITMQ_PASSWORD` to letters
> and digits, because the API builds a URL from it.
>
> Postgres and RabbitMQ keep the password they were created with in their volumes,
> so editing `POSTGRES_PASSWORD` or `RABBITMQ_PASSWORD` later changes nothing but
> the API's side and locks it out. Use
> [the rotation procedure](#rotating-the-database-and-rabbitmq-passwords) instead.

> `LISTEN_HTTP_PORT` - This is default set to `80`. Make sure the port you choose to use is not preoccupied. (e.g `LISTEN_HTTP_PORT=8080`)

> `APP_DOMAIN` - This is default set to `localhost`. Set it to the domain or IP address you will use (eg. `hangar.example.com`).

> `WEB_URL` - This is default set to `http://${APP_DOMAIN}`. Change this to the FQDN you plan to use along with LISTEN_HTTP_PORT (eg. `https://plane.example.com:8080` or `http://[IP-ADDRESS]:8080`)

> `CORS_ALLOWED_ORIGINS` - This is default set to `http://${APP_DOMAIN}`. Change this to the FQDN you plan to use along with LISTEN_HTTP_PORT (eg. `https://plane.example.com:8080` or `http://[IP-ADDRESS]:8080`). Each comma-separated entry must be an origin, a scheme and host with an optional port: a path, a `*` wildcard or `null` stops the API at startup. The bundled proxy serves every part of Hangar on one origin, so nothing here needs cross-origin access; list an origin only for a front end or browser client on another origin. Left empty, the API allows the origins of `WEB_URL`, `APP_BASE_URL`, `ADMIN_BASE_URL` and `SPACE_BASE_URL` and nothing else; it never allows every origin. See [docs/cross-origin-and-client-address.md](../../../docs/cross-origin-and-client-address.md).

> `TODOIST_IMPORTS_ENABLED` - This defaults to `0`. Enable it only after the
> dedicated private import bucket is verified and API, `import-worker`, and Beat
> services share the same configuration. Compose starts an isolated worker that
> consumes only the `imports` queue. Defaults allow one active import per user,
> two per workspace, 50,000 workspace rows per 24 hours, and 10 MiB of active
> workspace source data; preview and execute requests also have independent user
> and workspace rates. Invalid or out-of-range importer settings stop startup.
> Beat is required for durable redispatch, lease recovery, and the five-minute
> cleanup reconciler. See
> [Importing from Todoist](../../../docs/importing-from-todoist.md#operator-controls-and-recovery).

> `ENABLE_GOOGLE_CALENDAR_CAPACITY` - This defaults to `0`. Before setting it
> to `1`, register the Google OAuth callback at
> `https://<your-hangar-host>/auth/google/calendar/callback/`, configure the
> existing Google client ID and secret settings, and set
> `CALENDAR_TOKEN_ENCRYPTION_KEYS` to a comma-separated Fernet keyring with the
> newest key first. Hangar stores encrypted refresh tokens and calendar IDs;
> event names and descriptions are never requested or persisted.
> `CALENDAR_CAPACITY_USER_RATE` and `CALENDAR_CAPACITY_WORKSPACE_RATE` default
> to `20/minute` and `60/minute`; requests are also capped at 25 trainers and
> 14 days. Admission fails closed if Valkey is unavailable.

> HTTPS - The bundled proxy can issue certificates. Set `SITE_ADDRESS` to your domain (default `:80`, plain HTTP), `CERT_EMAIL` for the ACME account, optionally `CERT_ACME_DNS` for a DNS challenge, and keep `LISTEN_HTTPS_PORT` (default `443`) free.

> External services - To use your own Postgres, Redis, RabbitMQ or S3 instead of the bundled containers, set `DATABASE_URL`, `REDIS_URL`, `AMQP_URL`, and `USE_MINIO=0` with the `AWS_*` values in `plane.env`.
>
> The user in `AMQP_URL` must be allowed to configure, write and read Hangar's queues
> and exchanges `celery`, `email` and `imports`, from Hangar 0.9.16 also `external`
> and `bulk`, and to write to the default exchange (`amq.default`). Full rights (`.*`) on
> a virtual host of Hangar's own are the simplest choice, because Celery also uses
> control queues of its own. Check with
> `rabbitmqctl list_permissions -p <virtual host>`: the three patterns (configure, write,
> read) must match these names. Without the rights to `external` and `bulk`, RabbitMQ
> answers `ACCESS_REFUSED`, and webhooks and exports do not run. From
> 0.9.17, and with RabbitMQ 4.2.7, 4.3.1 or later, the log of `worker` then names
> every five minutes each of the two queues to which the user has no rights at all.
> Older RabbitMQ releases do not refuse this check. There, `external-worker` stops at
> its next start with `Unrecoverable error: AccessRefused`, which names the queue. If
> tasks wait in the queue, `worker` advises to start the external worker; that does not
> help until the user has the rights.

> Database error logging - The bundled Postgres (`plane-db`) logs a failed
> statement without its text or the values of the rejected row, either of which
> can hold a password hash or personal data. Its `command:` sets
> `log_min_error_statement=panic` and `log_error_verbosity=terse`; the error
> message and the name of a violated constraint are still logged. Command-line
> options take precedence over `postgresql.conf`, so an upgrade applies them to
> an existing data volume when `plane-db` restarts. Keep both options if you
> edit that command. An external database needs the same two settings in its
> server configuration (`postgresql.conf`, the managed service's parameters, or
> `ALTER SYSTEM SET` followed by `SELECT pg_reload_conf()`). To debug a database error, operators may lift `log_min_error_statement` and `log_error_verbosity` temporarily, then restore `panic` and `terse`.

> Database JIT compilation - The bundled Postgres (`plane-db`) also starts with
> `jit=off`. With PostgreSQL's default, the work item list and board queries of
> a project with roughly 1,000 work items or more are compiled again on every
> request, which takes longer than running them. An upgrade to a release with
> this option restarts `plane-db` and applies it to the existing data volume;
> keep it if you edit that command. For an external database, run
> `ALTER ROLE <role> SET jit = off;` as the role Hangar connects with (no
> superuser rights needed). It applies to new connections only, so restart
> Hangar and any connection pooler afterwards. Do not put the option in
> `DATABASE_URL` (`?options=-c%20jit%3Doff`) behind PgBouncer, which then
> refuses every connection.

There are many other settings you can play with. We suggest you also set up email (SMTP) so you can invite your teammates onto the platform. SMTP is not set in `plane.env`: configure it in the instance admin at `/god-mode` → Email after you start the services.

#### Client IP and rate limiting behind proxies

Every per-address limit keys on the client address the API reads from
`X-Forwarded-For`: `ANON_RATE_LIMIT` on unauthenticated API requests,
`INSTANCE_RATE_LIMIT` on page loads, `AUTHENTICATION_RATE_LIMIT` on sign-in, sign-up, magic links and
password and email changes, and the God Mode second-factor limits.
`NUM_PROXIES` in `plane.env` tells the API how many proxies appended to that
header, and the API takes the address that many entries from its end. It must
match the chain of HTTP proxies in front of the API:

- **Clients reach the bundled proxy directly**, or through a port forward or
  layer-4 load balancer that adds no HTTP headers: `NUM_PROXIES=1`. The API
  then uses the address the bundled proxy saw. `TRUSTED_PROXIES=private_ranges`
  also stops the bundled proxy passing on a header a client wrote. After
  setting `NUM_PROXIES=1`, sign in from outside your network and confirm with
  `./setup.sh logs api` that the `remote_addr` of your requests is your own
  public address, not a gateway or load-balancer address.
- **An HTTP load balancer, reverse proxy or CDN in front of the bundled
  proxy:** add its ranges to `TRUSTED_PROXIES` (space-separated, e.g.
  `TRUSTED_PROXIES=private_ranges 203.0.113.0/24`) so the bundled proxy keeps
  the address it forwarded, and add one to `NUM_PROXIES` per such hop (e.g.
  `NUM_PROXIES=2`). Each hop must append to `X-Forwarded-For`.

`NUM_PROXIES` must be empty or an integer from 0 to 10; anything else stops
the API, the migrator and the workers at startup.

What goes wrong when it does not match:

- **Empty (the default):** the whole header is the client identity. The
  bundled proxy trusts every IPv4 peer by default (`TRUSTED_PROXIES` is
  `0.0.0.0/0`) and appends to the header the client sent, so a client that
  sends a different `X-Forwarded-For` with each request gets a fresh budget
  each time and is never limited, including on sign-in.
- **Too low** (for example `1` behind another HTTP proxy): every client is
  keyed on that proxy's address and shares one budget, so ten sign-ins a
  minute across the whole instance lock everyone out, and more than
  `INSTANCE_RATE_LIMIT` page loads a minute make the web app report too many
  requests.
- **Too high:** the entry the API takes is one the client wrote, so the
  client chooses its key again.

The same value decides the address the API records in its request logs, the
API activity log, and session, last sign-in and security key records: the entry
at that position counted from the right (with fewer entries than
`NUM_PROXIES`, the first one). With `NUM_PROXIES` empty they record the
rightmost entry, which is the client behind the bundled proxy alone and your
proxy's address behind another. The runner audit trail records the
connection's peer instead. The bundled proxy keeps the `X-Forwarded-For`
entries the client sent and appends its own on the right: only the rightmost
entries, one per proxy that appends, come from your proxies, and everything to
their left is what the client sent. The API container publishes no port; keep
it that way, so that every request reaches it through the bundled proxy.
Per-address limits key an IPv6 client on its /64, so clients in one /64 share
a budget; IPv4 clients and recorded addresses keep the full address. See
[docs/cross-origin-and-client-address.md](../../../docs/cross-origin-and-client-address.md#the-client-address).

The Compose file keeps `NUM_PROXIES` empty because only the operator knows
what sits in front of the bundled proxy: with `SITE_ADDRESS` at its default
`:80`, TLS is usually terminated by a proxy in front, and a default of `1`
would put every user behind it on one budget. A new interactive install with
`setup.sh` asks how many HTTP proxies are in front and sets it, as
[Proceed with setup](#proceed-with-setup) shows; an unattended install leaves
it empty. `setup.sh` never asks on an upgrade and never changes a value already
set, so on an upgrade, or when your proxies change, set it in `plane.env`
yourself. Docker Swarm deploys the same file and reads the same `plane.env`;
the proxy publishes its ports in `host` mode, so it sees the client's address
rather than the routing mesh's.

`AUTHENTICATION_RATE_LIMIT` (default `10/minute`) is the per-IP limit for the
anonymous sign-in, sign-up and magic-link endpoints and for the signed-in
password change, first password and email change, in DRF format
`<count>/<second|minute|hour|day>`. Setting a first password is also limited to
ten attempts an hour per account. `API_KEY_RATE_LIMIT` (default `60/minute`)
limits requests made with an API key. `ASSET_UPLOAD_RATE_LIMIT` (default
`60/minute`) limits new file uploads per user: every request that creates a file
(an image, attachment, avatar, cover, logo or a copy of an existing file, from
the app, the public board or the API) spends the same budget, a duplicated page
spends one per image it embeds (a page with more images than the whole budget
is refused), and the request over the budget gets 429. Finishing, reading and
deleting an upload are not counted. `PAGE_DUPLICATE_RATE_LIMIT` (default
`30/minute`) also limits page duplicate requests per user, and
`ISSUE_EXPORT_RATE_LIMIT` (default `10/hour`) work item export requests per
user; an export also spends one unit of the upload budget.
`ISSUE_COPY_RATE_LIMIT` (default `30/hour`) limits copies of a work item with its
sub-work items per user; their images do not spend the budget. Every rate variable
takes DRF's `<count>/<period>` format (a count from 1 to 999999; the period is
read by its first letter, so `10/m`, `10/min` and `10/minute` are the same),
and a malformed value, `0/minute` included, stops the API, the migrator, the
workers and beat at startup, since they all load the same settings. The check
is stricter than DRF's own parser: `10 /minute`, `+10/minute` and `1_0/minute`
are refused. Up to Hangar 0.8.0, `AUTHENTICATION_RATE_LIMIT`,
`API_KEY_RATE_LIMIT`, `ANON_RATE_LIMIT`, the `ADMIN_WEBAUTHN_*_RATE` and the
`RUNNER_API_*_RATE` variables were read unchecked, and a malformed value broke
the requests they limit instead.

Two limits cover the other API requests without a session, per client address:

- `ANON_RATE_LIMIT` (default `30/minute`) is one budget for all but page loads.
- `INSTANCE_RATE_LIMIT` (default `300/minute`) is a separate budget for what
  every page load reads: the instance information (`GET /api/instances/`) and
  the maintenance notice (`GET /api/maintenance/`). The first counts for
  signed-in people too, the second only for signed-out ones, whose open tabs
  repeat it every minute. Both answers are cached.

The address is the one `NUM_PROXIES` selects, so people behind one public address,
such as an office, share both budgets. When page loads go over the limit, the web
app says that there were too many requests and opens by itself once the limit
allows it, usually within a minute; if that happens in normal use, raise
`INSTANCE_RATE_LIMIT` in `plane.env` and run `./setup.sh restart` (Swarm:
`./setup.sh redeploy`), after you [let the background tasks
finish](#let-the-background-tasks-finish-first). An empty value of either means
its default, not "no limit". Up to Hangar 0.9.14 page loads spent
`ANON_RATE_LIMIT`, and the Compose file did not pass that variable on. A value you
added to `plane.env` earlier had no effect and applies now: check it before you
upgrade, because a malformed one, such as `30` or `0/minute`, stops the API at
startup.

Three budgets limit sign-in per submitted email, on top of the per-IP limit and
whichever address the attempts come from: `ACCOUNT_SIGNIN_RATE_LIMIT` (default
`20/hour`) for password sign-in and sign-up, `ACCOUNT_MAGIC_RATE_LIMIT`
(default `30/hour`) for magic codes, and `ADMIN_SIGNIN_RATE_LIMIT` (default
`10/hour`) for the God Mode sign-in, which the app never spends. Each counts an
email that has no account the same as one that has, refuses with the same
`RATE_LIMIT_EXCEEDED` as the per-IP limit, and is not reset by a successful
sign-in or a password reset. They take DRF's format and stop the API at startup
when malformed. Every API container must share one `SECRET_KEY`. To clear one
email's budgets, for example an administrator locked out of God Mode:

```sh
docker compose exec api python manage.py clear_signin_budget admin@example.com --scope admin
```

Clearing is temporary relief while someone keeps trying: to keep a God Mode
lockout from returning, allow only your administrators' networks to reach
`/god-mode/` and `/api/instances/admins/` in the proxy or firewall in front of
Hangar. Match the TCP peer address (`remote_ip` in Caddy), or a forwarded address
only when `TRUSTED_PROXIES` lists exactly the real proxies, and match the
decoded, normalised path prefix. The per-IP limit is only as good as `NUM_PROXIES`: while it is empty the API
logs a `SECURITY:` warning at startup. See
[docs/sign-in-rate-limits.md](../../../docs/sign-in-rate-limits.md) for the rules
and the cost of a per-account budget.

Password resets and re-confirmations have their own limits, in the same format:
`ACCOUNT_RESET_RATE_LIMIT` (default `5/hour`) for forgotten-password requests per
submitted email, counted and refused alike whether the account exists or not
(`clear_signin_budget --scope reset` clears it); `PASSWORD_RESET_RATE_LIMIT`
(default `10/minute`) for new passwords set from a reset link, per client
address; and `SESSION_PASSWORD_RATE_LIMIT` (default `10/hour`) for confirmations
of the current password per signed-in account, such as a password change or
adding an email encryption key. A reset link is not limited by that last budget,
and the new password ends the account's other sessions;
`clear_signin_budget <email> --scope session` also clears it.

Restart the services after changing these values.

#### API worker processes

`GUNICORN_WORKERS` (default `2`) sets how many Gunicorn worker processes each
`api` container runs. Each worker holds its own memory and database connections,
so raise it with the host's CPU and RAM. Before Hangar 0.1.3 the Compose file
fixed it at `1` and `AUTHENTICATION_RATE_LIMIT` was not passed to the API, so
changing either in `plane.env` had no effect; both now apply after a restart.
Docker Swarm deploys the same file and reads the same values.

The default was `1` up to Hangar 0.9.13, and `./setup.sh upgrade` keeps the value
in your `plane.env`. To get the second worker on an existing installation, set
`GUNICORN_WORKERS=2` there and run `./setup.sh restart` (Swarm:
`./setup.sh redeploy`), after you [let the background tasks
finish](#let-the-background-tasks-finish-first). It takes about 90 MB of memory
more and lets the API answer two requests at the same time.

#### Background worker processes

Background tasks run in four services, each with a number of processes, which
is how many tasks it runs at the same time:

| Service           | Runs                                                                               | Setting                             | Default                       |
| ----------------- | ---------------------------------------------------------------------------------- | ----------------------------------- | ----------------------------- |
| `worker`          | Activity, notifications, mail, page versions                                       | `CELERY_WORKER_CONCURRENCY`         | One per CPU core, up to 4     |
| `external-worker` | Webhooks, link titles, Google Calendar, exports, project copies, scheduled deletes | `EXTERNAL_WORKER_CONCURRENCY`       | One per two CPU cores, 2 to 4 |
| `mail-worker`     | Encrypted mail and repeated deliveries (`EMAIL_DELIVERY_V2_ENABLED=1`)             | `EMAIL_WORKER_CONCURRENCY`          | One per CPU core, up to 2     |
| `import-worker`   | Todoist imports                                                                    | `TODOIST_IMPORT_WORKER_CONCURRENCY` | 2                             |

Up to Hangar 0.9.15, `worker` and `mail-worker` each started one process per CPU
core of the host, 32 on a host with 16 cores. A process takes about 70 MB of
memory when idle and up to one database connection while it runs a task. The first
three settings are empty in `plane.env`, which means the default, and
`./setup.sh upgrade` keeps a value you set. Going back to 0.9.15 drops these lines
from `plane.env`, so note your values first. A set value is used as it is.
Anything but a whole number from 1 to 64 stops that worker at startup, and its
log names the setting. The default counts the cores the container may use, so
`cpuset` lowers it. A CPU quota (`cpus`) does not. Check a changed
`CELERY_WORKER_CONCURRENCY` before you restart: with podman-compose 1.3.0, a wrong
value kept the whole site down, because `web` waits for `worker`. This was not tested
with Docker.

`external-worker` does the slow work, so that activity, notifications and mail
such as sign-in codes do not wait for it. Up to Hangar 0.9.15 `worker` did it
too. There is one exception: a task that has waited for six hours moves to
`worker`, also while `external-worker` runs. If `external-worker` falls that far
behind, `worker` gets slow tasks again and the rest can wait for them.

**Webhooks can arrive later than up to 0.9.15**, also on hosts with 4 cores, because
fewer of them run at the same time. The [`0.9.16`
notes](../../../docs/releases/hangar-v0.9.16.md) give measured delays. A webhook
delivery occupies a process of `external-worker` until the receiver answers, for up to
90 seconds, and each changed field of a work item is one delivery per webhook. While
all its processes wait, further deliveries wait too. Exports and project copies have a
queue of their own in the same worker and get the next free process in turn, so they
start within a minute or two. As a rule, you need more processes than deliveries per
second times the seconds the receiver takes: one delivery a second to a receiver that
takes 2 seconds needs 3, two a second to one that takes 5 seconds need 11. If webhooks
or exports come late, raise `EXTERNAL_WORKER_CONCURRENCY`, which takes about 70 MB of
memory for each process when idle and more under load, and run `./setup.sh restart`
(Swarm: `./setup.sh redeploy`). On Compose the waiting tasks run after the restart;
only running ones are cut off. For Swarm, see [Let the background tasks finish
first](#let-the-background-tasks-finish-first).

A receiver that does not answer is the usual cause of a long queue. Under load it can
delay all other webhooks by minutes, until Hangar turns its webhook off, when a
delivery has failed six times. Deliveries that are still
queued for a webhook that is off are skipped: they are not sent later and do not
appear in the webhook's log, only as `delivery skipped` in the log of the worker.

`EXTERNAL_QUEUE_ENABLED: "1"` in the Compose file sends the slow tasks to the
queues `external` and `bulk`, which `external-worker` reads. If you keep a
Compose file of your own, add both or neither:

- With neither, `worker` does everything, as before. A new image alone changes
  nothing. If the two queues never existed, a check that `worker` runs every five
  minutes leaves two harmless `not_found` lines in the RabbitMQ log.
- With the setting but without a running `external-worker` (removed, stopped, or
  `EXTERNAL_WORKER_REPLICAS=0`), webhooks and exports wait. Every five minutes
  the log of `worker` then says how many wait and that no worker reads their
  queue. If `external-worker` stops again after you start it, its own log has the
  reason, for example missing rights in RabbitMQ (`AccessRefused`). After six hours
  RabbitMQ moves each waiting task to `worker`, which runs it. `./setup.sh stop`,
  `restart` and `upgrade` keep the waiting tasks, and the six hours go on while Hangar
  is stopped.

Hangar 0.9.15 and older do not see these tasks, so [let the background tasks
finish](#let-the-background-tasks-finish-first) before you go back. With a
RabbitMQ of your own (`AMQP_URL`), `worker` gets what was still waiting in these
queues six hours after it was queued.

#### API database connections

`API_DATABASE_POOL_SIZE` (default `20`) is the most database connections one API
worker process keeps open and reuses. Before, every request opened its own
connection and closed it again, without a limit. The API uses up to
`GUNICORN_WORKERS` x `API_DATABASE_POOL_SIZE` connections in each `api`
container, 40 by default; the bundled PostgreSQL accepts 1,000. If you use your
own database, compare the sum with its limit and leave room for the workers,
which connect without a pool. `0` returns to a new connection for every request.

A request that gets no connection for 10 seconds fails with a `500`, and the API
log names `PoolTimeout`. Saving a trainer's calendar selection or disconnecting
Google holds one connection while Google answers, up to 10 seconds per call, so
do not set the pool to only a few connections. Completing an upload also holds a
connection while the object storage checks and copies the file. When the storage
does not answer, each call to it ends after about a minute.

When the database restarts, requests that are using a connection at that moment
fail; the API then replaces its connections by itself and needs no restart. When
the database host disappears without closing them, the API notices after 5
seconds, or after about 20 seconds while it waits for a query. To change this,
set `tcp_user_timeout` (milliseconds) or `keepalives_idle` (seconds) in
`DATABASE_URL`, for example `?tcp_user_timeout=15000`.

#### Live server address for the API

When a page is duplicated, or work items are copied with a project, the API
sends the copied description to the Live server, which rebuilds the stored
document state the editor opens. `LIVE_BASE_URL` tells the API where Live is;
the path `/live/` is added to it. The Compose file defaults it to
`http://live:3000`, the `live` service of the same stack, so it needs no entry in
`plane.env`. Set it there only when Live runs somewhere else, and restart.

Before Hangar 0.9.10 the Compose file did not pass `LIVE_BASE_URL` to the API, so
the API skipped this step without an error: a duplicated page was stored without
the rebuilt document state, and copied work items were reported as
`work_items:descriptions-not-reconverted`. The default applies after
`./setup.sh upgrade`; no edit to `plane.env` is needed. Docker Swarm deploys the
same file and reads the same value.

`LIVE_BASE_URL` is not a browser origin: the API does not accept it as the
`Origin` of a cookie-authenticated write, and does not allow it for CORS.

#### Embedding published boards

`HANGAR_SPACE_FRAME_ANCESTORS` decides which sites may show a published board
(Spaces) in a frame. Empty, the default, means `'self'`: only this instance.
It takes `'self'`, `'none'` on its own (nobody), or `https://host[:port]`
origins separated by spaces; a host may start with a `*.` wildcard, for a domain
you control only. A wildcard over a public suffix, such as `*.github.io` or
`*.co.uk`, lets any tenant of that suffix frame your boards. Wrap the value in
double quotes, or the single quotes around `'self'` and `'none'` are lost: both
`setup.sh` (`startServices`) and `swarm.sh` source `plane.env` as shell. For the
same reason the value must not contain `$`, a backtick or `\`; a valid value
never needs them:

```
HANGAR_SPACE_FRAME_ANCESTORS="'self' https://intranet.example.com"
```

Only the board follows the list; the sign-in page and every other space page
can still be framed by this instance only. An invalid value is logged by the
`space` container and treated as `'self'`. Only `space` receives it. Restart
the services (Compose) or redeploy the stack (Swarm) after changing it. The
other Content-Security-Policy settings (`HANGAR_CSP_*`) are not configurable on
this deployment. See
[content-security-policy.md](../../../docs/content-security-policy.md#configuration)
for the full grammar and the headers that result. Up to Hangar 0.8.0-rc.1 the
Compose file did not pass this variable, so setting it had no effect. An
upgraded install gets an empty entry unless `plane.env` already set it, in which
case that value now applies: check any existing value before upgrading.

---

### Continue with setup - Start Server (Docker Compose)

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `2` to start the services

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 2
```

Expect something like this.  
![Downloading docker images](images/download.png)

Be patient as it might take sometime based on download speed and system configuration. If all goes well, you must see something like this

![Downloading completed](images/started.png)

This is the confirmation that all images were downloaded and the services are up & running.

You have successfully self hosted `Hangar` instance. Access the application by going to IP or domain you have configured it (e.g `https://plane.example.com:8080` or `http://[IP-ADDRESS]:8080`)

---

### Stopping the Server / Remove Stack

In case you want to make changes to `plane.env` variables, we suggest you to stop the services before doing that.

#### Let the background tasks finish first

`./setup.sh stop`, `restart` and `upgrade` remove the containers. Background tasks
still waiting in the bundled RabbitMQ stay in its volume and run after the next
start. A task that is already running is cut off if it does not end within about ten
seconds, so choose a quiet time and wait for running exports to finish.

Sign-in codes and codes for a changed address keep working after a restart, until they
expire after ten minutes. Request limits go on across a restart of the API as well: wait
until the time of the limit is over. To clear the sign-in limits of one account, run
[`clear_signin_budget`](../../../docs/sign-in-rate-limits.md). Up to 0.9.17, and after a
rollback to it, the API empties the cache when it starts, so codes requested before stop
working, also those already delivered; request a new one.

**Up to Hangar 0.9.15 the waiting tasks are lost**
([#778](https://github.com/szymczag/hangar/issues/778)): notifications, emails,
history entries or webhook requests can be missing, while the edits themselves are
saved. Let the queues run empty first when you

- upgrade from 0.9.15 or older, also to a release that keeps the tasks;
- go back to 0.9.15 or older;
- stop or restart 0.9.15 or older.

Run this in the folder that contains `plane-app/`, as its owner or as root, with
`docker-compose` where only that is installed. Running exports are not in these
numbers, because most tasks leave the queue when they start:

```bash
docker compose -f plane-app/docker-compose.yaml --env-file plane-app/plane.env \
  exec plane-mq rabbitmqctl -q list_queues -p plane \
  name messages_ready messages_unacknowledged
```

With podman-compose 1.3.0, and seen only there, commands with
`-f plane-app/docker-compose.yaml` fail with "No such file or directory": run them
inside `plane-app/` with `-f docker-compose.yaml --env-file plane.env`.

Go on when both numbers are 0 for `celery`, `external`, `bulk`, `email` and
`imports`, and ignore the other queues. Hangar 0.9.15 and older have no `external`
and `bulk`. If you changed `RABBITMQ_VHOST`, use it in place of `plane`. The
second number counts running imports and tasks that a worker holds until a set
time: the cleanup after an upload waits 11 minutes, and for some images from old
releases about an hour. A webhook request that its receiver does not answer is
tried again up to five times, up to ten minutes apart. From 0.9.17, an invitation
or account notice waits there too while the mail server is unreachable, for up to about
three hours and 20 minutes. If you do not wait in one of
the three cases above, those tasks do not run. A lost export then stays "queued" in
the list for good: start it again. A lost project copy starts again by itself, normally
within about 10 minutes once Hangar runs again. Until it is finished, other copies with
work items in that workspace are refused.

**Going back to 0.9.15 or older and upgrading again.** Tasks that were still waiting
when you went back stay in the volume and run after the second upgrade, however old
they are. A webhook receiver can then get old data after newer data. People can get
late emails: codes for signing in or changing an email address have expired by then,
but a password reset email has a new link that works. If you also put back an older
database, such a task can delete data that exists again there. If you did not let the
queues run empty before going back, throw the old tasks away after the second
`./setup.sh upgrade`, before `./setup.sh start`. Keep `celery` last, because tasks
from `external` and `bulk` move there after six hours:

```bash
(
cd plane-app || exit
compose() { docker compose -f docker-compose.yaml --env-file plane.env "$@"; }
compose up -d plane-mq
until compose exec plane-mq rabbitmqctl -q await_startup; do sleep 2; done
for queue in external bulk email imports celery; do
  compose exec plane-mq rabbitmqctl purge_queue -p plane "$queue"
done
)
```

Error lines can appear while it waits for RabbitMQ to start. For a queue that was
never used, the message says that it "was not found"; ignore that. If you changed
`RABBITMQ_PASSWORD` in between, see
[the rotation procedure](#rotating-the-database-and-rabbitmq-passwords).

**Old folders.** Up to 0.9.15, RabbitMQ made a new folder in the `rabbitmq_data`
volume each time its container was created. Hangar neither reads nor deletes the old
ones. They can add up: after many upgrades they took about 270 MB on a test
installation. To remove them for good, together with the lost tasks in them, run this
while the services are running. It keeps only `rabbit@plane-mq`, the folder that Hangar
uses from 0.9.16 on. On 0.9.15 or older another folder is in use, and the command does
nothing. Do not run it if you set `RABBITMQ_NODENAME` yourself:
your RabbitMQ then uses a folder that this command would delete.

```bash
docker compose -f plane-app/docker-compose.yaml --env-file plane-app/plane.env \
  exec plane-mq sh -c 'test "$(hostname)" = plane-mq &&
  cd /var/lib/rabbitmq/mnesia && test -d rabbit@plane-mq &&
  find . -mindepth 1 -maxdepth 1 ! -name "rabbit@plane-mq*" -exec rm -rf {} +'
```

Docker Swarm uses the same Compose file, but was not tested for this. Let the queues
run empty before you remove, redeploy or upgrade the stack: run the `rabbitmqctl`
command with `docker exec` in the `plane-mq` container on the node that runs it. The
volume belongs to that node, so if `plane-mq` moves to another one, it starts there
without the waiting tasks.

#### Docker Compose

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `3` to stop the services

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 3
```

If all goes well, you must see something like this

![Stop Services](images/stopped.png)

#### Docker Swarm

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `2` to stop the services

```bash
Select an Action you want to perform:
   1) Deploy Stack
   2) Remove Stack
   3) View Stack Status
   4) Redeploy Stack
   5) Upgrade
   6) View Logs
   7) Exit

Action [3]: 2
```

If all goes well, you will see the confirmation from docker cli

---

### Restarting the Server / Redeploy Stack

In case you want to make changes to `plane.env` variables, without stopping the server or you noticed some abnormalies in services, you can restart the services with `RESTART` / `REDEPLOY` option. [Let the background tasks finish first](#let-the-background-tasks-finish-first).

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `4` to restart the services

#### Docker Compose

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 4
```

If all goes well, you must see something like this

![Restart Services](images/restart.png)

#### Docker Swarm

```bash
   1) Deploy Stack
   2) Remove Stack
   3) View Stack Status
   4) Redeploy Stack
   5) Upgrade
   6) View Logs
   7) Exit

Action [3]: 4
```

If all goes well, you will see the confirmation from docker cli

On a stop or restart, `live` closes the editors' connections, stores every open
page and exits within `LIVE_SHUTDOWN_TIMEOUT_SECONDS` (25 s by default in
`docker-compose.yml`, 3 to 300), below the service's 30 s `stop_grace_period`.
Open editors reconnect on their own once it is back. If you set a longer value
in `plane.env`, raise `stop_grace_period` with it.

---

### Upgrading Hangar Version

It is always advised to keep Hangar up to date with the latest release.

> **Back up first.** Run `./setup.sh backup` ([Backup Data](#backup-data-docker-compose))
> while the services are running, and copy `plane-app/plane.env` next to the
> backup, before every upgrade. `setup.sh backup` copies the database's data
> directory out of the running `plane-db` container rather than dumping it, so
> take it while nobody uses the instance, and keep a `pg_dump` beside it as
> [Backup Data](#backup-data-docker-compose) shows. Docker Swarm has no backup
> action: back up the volumes on the node that holds them. The upgrade runs
> the new release's database migrations when it starts, and **putting the previous
> images back does not undo them**: the previous release may refuse to start on the
> migrated database, or run on a schema it does not know. If the release notes say
> that it runs on the migrated database, follow their rollback steps. Otherwise,
> restore that backup with its `plane.env` (see [Restore Data](#restore-data-docker-compose)) and
> start the previous release. Anything written after the backup is lost. Before you go
> back, [let the background tasks finish](#let-the-background-tasks-finish-first):
> those still waiting are lost, or run late once you upgrade again.
>
> Each stable release is tested on this path before it is published: the previous
> stable release is installed from its release assets, filled with data, backed up,
> upgraded with the new `setup.sh --yes upgrade`, and the backup is restored into a
> fresh install; the data, the uploaded files, password sign-in and API keys are
> checked after both steps.
>
> **Download the new release's `setup.sh` first.** The upgrade runs your local
> copy of the script, and the script does not update itself: `upgrade` fetches
> the new release's `docker-compose.yml`, `variables.env` and
> `migrate-object-storage.sh` (`swarm.sh`: `docker-compose.yml` and
> `variables.env`), but never a new `setup.sh`, `swarm.sh` or `restore.sh`, and it
> never runs one it downloaded. Whatever the new script changes in the
> installer itself only takes effect once you run it. In particular, an upgrade
> to hangar-v0.3.0 or later run with the hangar-v0.2.2 script, or an older one,
> installs the new images but leaves `plane.env` and `plane.env.bak` at the
> umask's mode, readable by other local users. Likewise, an upgrade to
> hangar-v0.4.0 or later run with the hangar-v0.3.0 script, or an older one,
> goes ahead without the release check described below and leaves that old
> script in place, so it cannot warn you before the next upgrade either.
> Upgrade in five steps:
>
> 1. Replace `setup.sh` with the new release's script, and verify it before it
>    replaces the old one. Run `./setup.sh update-script` (below), or, with a
>    script that does not have that action yet (up to hangar-v0.3.0), download
>    the new script together with the release's `SHA256SUMS` and
>    `SHA256SUMS.sigstore.json` into a folder of its own, check them with
>    `cosign verify-blob` and `sha256sum`, and only then copy the script over
>    the old one, as the commands under
>    [An outdated script refuses to upgrade](#upgrading-hangar-version) below
>    show. For Swarm, download `swarm.sh` instead and copy it over your
>    `setup.sh`. Do not download the new script straight over the working one
>    (`curl -o setup.sh`): a download that fails or does not verify would then
>    have replaced the only script you have.
> 2. Docker Compose: back up with `./setup.sh backup`, keep
>    `plane-app/plane.env` with it
>    (`install -m 600 plane-app/plane.env plane-app/backup/<folder>/plane.env`),
>    and take a `pg_dump` as [Backup Data](#backup-data-docker-compose) shows.
>    The upgrade does not take a backup for you, and nothing else brings the
>    previous database back once the new release has migrated it.
> 3. [Let the background tasks finish](#let-the-background-tasks-finish-first), then
>    run `./setup.sh upgrade`. It checks the new release before it stops
>    anything. On Docker Compose it then stops the services, installs the new
>    release's files and **leaves every service stopped**: it ends with
>    `PLEASE VALIDATE AND START SERVICES` (scripts from releases after
>    hangar-v0.4.0-rc.1 also print the command that starts them). On Swarm it
>    redeploys the stack itself.
> 4. Docker Compose: check `plane-app/plane.env` for the new release's settings,
>    then start the services with `./setup.sh start`. Hangar stays down until
>    you do. Swarm: nothing to do, unless you change `plane.env`; then run
>    `./setup.sh redeploy`.
> 5. Check that `stat -c '%a' plane-app/plane.env` (`stat -f '%Lp'` on macOS)
>    prints `600`. A script from hangar-v0.3.0 or later prints
>    `NOTICE: restricted to the owner, ...` on its first run, whatever the action,
>    when it tightens anything, and nothing once everything is owner-only. If you
>    already upgraded with an older script, download the new one and run any
>    action with it, for example `./setup.sh start` (Swarm: `./setup.sh status`).
>
> **An outdated script refuses to upgrade.** Every `setup.sh` and `swarm.sh`
> published after hangar-v0.3.0 names the release it belongs to (the release
> workflow writes it into `SCRIPT_RELEASE`; `SHA256SUMS` covers the result). When
> `install` or `upgrade` (Swarm: the first deploy, and `upgrade`) would go to a
> newer release, the script stops before it asks, downloads, stops a service or
> changes a file. It prints an `ERROR` that names both releases, and the
> commands that fetch and verify the new script:
>
> ```sh
> mkdir -p hangar-vX.Y.Z && cd hangar-vX.Y.Z
> curl -fsSL -O https://github.com/szymczag/hangar/releases/download/hangar-vX.Y.Z/setup.sh \
>   -O https://github.com/szymczag/hangar/releases/download/hangar-vX.Y.Z/SHA256SUMS \
>   -O https://github.com/szymczag/hangar/releases/download/hangar-vX.Y.Z/SHA256SUMS.sigstore.json
> cosign verify-blob --bundle SHA256SUMS.sigstore.json \
>   --certificate-identity https://github.com/szymczag/hangar/.github/workflows/build-branch.yml@refs/tags/hangar-vX.Y.Z \
>   --certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS
> sha256sum --check --ignore-missing SHA256SUMS # macOS: shasum -a 256 --check --ignore-missing SHA256SUMS
> cd .. && cp hangar-vX.Y.Z/setup.sh ./setup.sh && chmod 755 ./setup.sh
> ./setup.sh upgrade
> ./setup.sh start # Docker Compose: the upgrade leaves the services stopped
> ```
>
> Run them in the folder that holds `setup.sh` and `plane-app/`, and
> [let the background tasks finish](#let-the-background-tasks-finish-first) before
> `./setup.sh upgrade`. If
> `cosign verify-blob` or `sha256sum --check` fails, stop there: the old
> `setup.sh` has not been touched. For Swarm the script asset is `swarm.sh`
> (`curl ... -O .../hangar-vX.Y.Z/swarm.sh`, then
> `cp hangar-vX.Y.Z/swarm.sh ./setup.sh`), and the `start` line does not
> apply. The script's own refusal prints these commands with the release and
> paths filled in.
>
> | Action                                                             | Target release newer than the script | Same or older (rollback) |
> | ------------------------------------------------------------------ | ------------------------------------ | ------------------------ |
> | `install`, `upgrade` (Swarm: first `deploy`, `upgrade`)            | refuses, nothing changed             | proceeds                 |
> | `start`, `stop`, `restart` (Swarm: `deploy`, `remove`, `redeploy`) | `WARNING`, then proceeds             | proceeds                 |
> | `upgrade` that finds the deployment already on the latest release  | `WARNING`                            | nothing to do            |
>
> `start`, `stop` and `restart` only run what is already installed, and an
> operator must always be able to stop or restart a deployment, so they warn
> instead of refusing. To install or upgrade with the old script anyway, set
> `HANGAR_ALLOW_OLD_SCRIPT=1` or pass `--allow-old-script`; it prints one
> `WARNING` and skips whatever the newer script would have done. A script
> downloaded from a branch or run from a checkout says `SCRIPT_RELEASE=unreleased`
> and is not checked, and neither is a target that is not a release (`local`).
> Scripts up to hangar-v0.3.0 carry no release and cannot make this check.
>
> **`update-script`.** `./setup.sh update-script` (also `swarm.sh`) downloads the
> script of the latest release, or of `HANGAR_RELEASE=vX.Y.Z`, into a scratch
> directory beside the script, checks it exactly as
> [the deployment files](#how-setupsh-verifies-what-it-downloads) are checked
> (`SHA256SUMS`, and the Cosign signature of `SHA256SUMS`), checks that it
> names that release, and renames it over the old script with mode `755` and the old
> script's owner. The old script stays whole until that rename, so a failed
> check leaves it as it was. It does not run the new script; run
> `./setup.sh upgrade` yourself afterwards, and on Docker Compose
> `./setup.sh start` after that. It changes nothing when the script
> is already from that release or a newer one, and refuses a script reached
> through a symbolic link and releases up to hangar-v0.1.0, which publish no
> `SHA256SUMS`; use the commands above then.
>
> `update-script` checks the signature only when `cosign` is installed. Without
> it, it prints a `WARNING` and compares the script only with the `SHA256SUMS`
> downloaded from the same release, which shows that the two agree, not that
> the release workflow published them. Install Cosign, and run
> `HANGAR_REQUIRE_SIGNATURE=1 ./setup.sh update-script` to make the signature
> check mandatory: without Cosign it then refuses and leaves the old script as
> it was.
>
> **Object-storage credentials.** The bundled object storage takes its login from `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` in `plane.env`, and the proxy serves its S3 API on the application's origin. Older templates shipped the public pair `access-key` / `secret-key`, which let anybody sign requests that list, read, overwrite or delete uploads. `setup.sh` now generates a random pair on install, and on upgrade replaces any pair whose secret is still `secret-key`; it prints a notice when it does. The API and the object storage pick the new pair up together when the services start, and uploads stay where they are. The old pair is kept as `LEGACY_MINIO_ROOT_USER` / `LEGACY_MINIO_ROOT_PASSWORD` for `migrate-object-storage.sh`, which still needs it to read a volume written by MinIO. A pair you set yourself, or external S3 storage (`USE_MINIO=0` or another `AWS_S3_ENDPOINT_URL`), is left alone; with `USE_MINIO=0` the bundled storage stays idle and is not routed (see [External S3](#object-storage-minio-to-seaweedfs)). If anything outside Hangar used the old pair, give it the new one.
>
> If the API logs `SECURITY: AWS_SECRET_ACCESS_KEY is the placeholder` (for example after an upgrade run with an older `setup.sh`), replace the pair by hand: stop the services, set `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` in `plane.env` to random values (`LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 40`), set `LEGACY_MINIO_ROOT_USER=access-key` and `LEGACY_MINIO_ROOT_PASSWORD=secret-key` if uploads still wait for `migrate-storage`, and start the services again.

> **Secrets and passwords.** Earlier templates shipped `SECRET_KEY` and
> `LIVE_SERVER_SECRET_KEY` as `change-this-key-on-deployment`, and `plane` as the
> database and RabbitMQ password. On upgrade, `setup.sh`:
>
> - replaces `SECRET_KEY` and `LIVE_SERVER_SECRET_KEY` when they are empty or a
>   template value, and prints a `NOTICE`. **Everybody is signed out once** and
>   signs in again, and pending password-reset links stop working. Settings
>   saved in God Mode (SMTP password, sign-in provider secrets) were encrypted with
>   the old key; the API re-encrypts them with the new one on its first start and
>   logs `... re-encrypted with the current SECRET_KEY.` for each. Workspace and
>   project invitation links keep working: their tokens are stored and compared
>   as they are, not verified with the key. Keys you set yourself are kept.
> - **refuses**, before it stops or changes anything, when the key would be
>   replaced and `ENABLE_GOOGLE_CALENDAR_CAPACITY=1`; see
>   [below](#replacing-a-template-secret_key-with-google-calendar-capacity).
> - **keeps** `POSTGRES_PASSWORD=plane` and `RABBITMQ_PASSWORD=plane` on a deployment
>   whose volumes already exist, and prints a `WARNING`: the database and broker
>   were created with that password, and changing it in `plane.env` alone would
>   lock the API out. Rotate them with
>   [the procedure below](#rotating-the-database-and-rabbitmq-passwords) when it
>   suits you. A password is generated only for a deployment that has no volume
>   yet.
> - pins `DATABASE_URL` or `AMQP_URL` to the old `plane:plane` URL, with a
>   `WARNING`, in one case only: the previous `docker-compose.yaml` connected with
>   that fixed URL and ignored `POSTGRES_*` / `RABBITMQ_*`, so a deployment that
>   edited those after its first start kept working on the old login. Pinning the
>   URL keeps it working; rotate the password with the procedure below and then
>   empty the URL.
>
> The API and Live now refuse to start with an empty or template `SECRET_KEY` or
> `LIVE_SERVER_SECRET_KEY`. If you upgrade the images without running
> `setup.sh upgrade`, set both to random values yourself (`openssl rand -hex 32`).
>
> **Hardening.** Every service runs with `no-new-privileges`; the application
> containers and the bundled object storage drop all Linux capabilities, and the
> proxy keeps only `NET_BIND_SERVICE`. Postgres, Valkey, RabbitMQ and the API
> report their health in `docker compose ps`, and the API and workers wait for
> healthy data services before starting. If you added your own services or
> mounts to `docker-compose.yaml`, check they still start under these settings.
>
> Docker Swarm ignores `depends_on` and its schema rejects the form used for the
> health ordering, so `swarm.sh` deploys a copy without those blocks,
> `plane-app/docker-stack.yml`, written on every deploy.
>
> **Unattended upgrades.** Pass `--yes` (`./setup.sh --yes upgrade`) or set
> `HANGAR_ASSUME_YES=1` to skip the confirmation prompt and keep the screen. An
> unattended run refuses, rather than starts, a local image build. Set
> `HANGAR_RELEASE=vX.Y.Z` to install or upgrade to that release rather than the
> latest one the GitHub API reports; `swarm.sh` reads `HANGAR_RELEASE` too.
> Add `HANGAR_REQUIRE_SIGNATURE=1` (and install Cosign) so an unattended upgrade
> refuses files it cannot verify; see
> [How `setup.sh` verifies what it downloads](#how-setupsh-verifies-what-it-downloads).

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `5` to upgrade the release.

#### Docker Compose

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 5
```

By choosing this, it downloads and verifies the new release, then stops the services and installs the new `docker-compose.yaml` and `plane.env` (your previous `plane.env` is kept as `plane.env.bak`).

You must expect the below message

![Alt text](images/upgrade.png)

The script exits when the upgrade is done and **leaves every service stopped**. It ends with `PLEASE VALIDATE AND START SERVICES`; a script from a release after hangar-v0.4.0-rc.1 also prints the command that starts them:

```bash
The services are stopped. Check /path/to/plane-app/plane.env for the new release's settings, then start them with:

    ./setup.sh start
```

> It is very important for you to validate the `plane.env` for the new changes.

Once done with making changes in `plane.env` file, start the services with `./setup.sh start` (or select `2` from the menu, as in [Start Server](#continue-with-setup---start-server-docker-compose)). Hangar stays down until you do.

#### Docker Swarm

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `5` to upgrade the release.

```bash
   1) Deploy Stack
   2) Remove Stack
   3) View Stack Status
   4) Redeploy Stack
   5) Upgrade
   6) View Logs
   7) Exit

Action [3]: 5
```

By choosing this, it asks for confirmation, downloads the latest `docker-compose.yml` and `plane.env` (your previous `plane.env` is kept as `plane.env.bak`), and redeploys the stack automatically.

> It is very important for you to validate the `plane.env` for the new changes. If you change it, run `Redeploy Stack` again.

#### Replacing a template SECRET_KEY with Google Calendar capacity

Google Calendar capacity derives one kind of stored identifier from
`SECRET_KEY`: the key that ties a training imported from Google (with
`ENABLE_GOOGLE_TRAINING_MATERIALIZATION=1`) to its occurrence and to the session it
was linked to. It comes from the Google event itself, so it cannot be recomputed
without reading every event again.

These are not affected:

- each trainer's calendar selection. The calendar picker and availability read the
  selected calendars from their copies encrypted with
  `CALENDAR_TOKEN_ENCRYPTION_KEYS`, which this upgrade does not change. Before
  0.9.10 the picker compared hashes keyed with `SECRET_KEY` and showed nothing
  selected after the rotation, although availability still used the selection;
  0.9.10 shows the selection again without any action;
- the invitations Hangar writes into trainers' calendars: each keeps the Google
  event ID stored when it was planned.

So when `SECRET_KEY` is a template value and `ENABLE_GOOGLE_CALENDAR_CAPACITY=1`,
`setup.sh upgrade` and `swarm.sh` stop with an `ERROR` before they stop or
change anything. To go ahead, run the upgrade with
`HANGAR_ROTATE_SECRET_KEY=1 ./setup.sh upgrade`, and expect:

- trainings already imported from Google to be recognised as new occurrences on
  the next sweep, so their links to sessions have to be made again. The next full
  sweep marks the old occurrences as disappeared, and they are deleted after
  `GOOGLE_TRAINING_RETIRED_RETENTION_DAYS`.

#### Rotating the database and RabbitMQ passwords

Postgres and RabbitMQ store their password in their volumes, so the password is
changed inside each service first and in `plane.env` second. Run this from the
folder that holds `plane-app/` with the services running; the users below are
`POSTGRES_USER` and `RABBITMQ_USER` from `plane.env` (`plane` by default).

```bash
cd plane-app
compose() { docker compose -f docker-compose.yaml --env-file plane.env "$@"; }

# 1. New random passwords (letters and digits only).
NEW_DB_PASSWORD=$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 32)
NEW_MQ_PASSWORD=$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 32)

# 2. Change them inside Postgres and RabbitMQ.
# psql over the local socket, which needs no password; the container's PGHOST
# would otherwise send it over TCP, which does. The statement goes in on stdin
# (printf is a shell builtin), so the password is on no command line.
printf "ALTER ROLE plane WITH PASSWORD '%s';\n" "$NEW_DB_PASSWORD" \
  | compose exec -T plane-db psql -h /var/run/postgresql -U plane -d plane
compose exec plane-mq rabbitmqctl change_password plane "$NEW_MQ_PASSWORD"

# 3. Write them to plane.env. If the upgrade pinned DATABASE_URL or AMQP_URL to
#    the old plane:plane URL, empty it in the same edit.
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$NEW_DB_PASSWORD/; s/^RABBITMQ_PASSWORD=.*/RABBITMQ_PASSWORD=$NEW_MQ_PASSWORD/" plane.env
cd ..

# 4. Restart, so every container connects with the new passwords.
./setup.sh restart
```

On 0.9.15 or older, [let the background tasks
finish](#let-the-background-tasks-finish-first) before step 1, because the restart
loses those still waiting. On macOS use `sed -i ''`.
Between steps 2 and 4 the running containers keep their open connections; new
connections fail until the restart, so do it in one go. For Docker Swarm, run step
2 with `docker exec` in the `plane-db` and `plane-mq` containers on the node that
runs them (`docker ps -q -f name=<stack>_plane-db`), then redeploy the stack after
step 3.

Up to 0.9.15, a `RABBITMQ_PASSWORD` changed only in `plane.env` took effect at the
next `./setup.sh restart`. Now RabbitMQ keeps the password, and the API and workers
cannot log in: opening the work item list, creating and editing fail with error 500.
Look for `ACCESS_REFUSED` in the log of `beat-worker`. The log of `api` shows it only
once somebody uses Hangar. `worker`, `external-worker`, `mail-worker` and
`import-worker` stop with exit code 1. From 0.9.17 they log the reason, as
`Unrecoverable error: AccessRefused (ACCESS_REFUSED ...)`; in 0.9.16 they do not. This also
happens if you change it after going back to 0.9.15 or older and then upgrade again.
Give RabbitMQ the password that is in `plane.env`, then run `./setup.sh restart`. With
podman-compose 1.3.0, run the command inside `plane-app/` with
`-f docker-compose.yaml --env-file plane.env`:

```bash
docker compose -f plane-app/docker-compose.yaml --env-file plane-app/plane.env \
  exec plane-mq rabbitmqctl change_password plane '<RABBITMQ_PASSWORD from plane.env>'
```

If `RABBITMQ_USER` was set to another name when Hangar was installed, use that name
instead of `plane`.

`RABBITMQ_USER` and `RABBITMQ_VHOST` are read only at the first start, too. Do not
change them on an existing installation. If you did, put the old values back in
`plane.env` and run `./setup.sh restart`.

---

### View Logs

There would a time when you might want to check what is happening inside the API, Worker or any other container.

Lets again run the `./setup.sh` command. You will again be prompted with the below options.

This time select `6` to view logs.

#### Docker Compose

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 6
```

#### Docker Swarm

```bash
   1) Deploy Stack
   2) Remove Stack
   3) View Stack Status
   4) Redeploy Stack
   5) Upgrade
   6) View Logs
   7) Exit

Action [3]: 6
```

#### Service Menu Options for Logs

This will further open sub-menu with list of services

```bash
Select a Service you want to view the logs for:
   1) Web
   2) Space
   3) API
   4) Worker
   5) Beat-Worker
   6) Migrator
   7) Proxy
   8) Redis
   9) Postgres
   10) Object Storage
   11) RabbitMQ
   0) Back to Main Menu

Service: 3
```

The `admin` and `live` services have no menu entry; view them with `docker compose -f plane-app/docker-compose.yaml logs -f admin` (or `live`), or with `docker service logs <stack>_admin` on Docker Swarm.

Select any of the service to view the logs e.g. `3`. Expect something similar to this

```bash
api-1  | Waiting for database...
api-1  | Database available!
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | Waiting for database migrations to complete...
api-1  | No migrations Pending. Starting processes ...
api-1  | Instance registered
api-1  | ENABLE_SIGNUP loaded with value from environment variable.
api-1  | ENABLE_EMAIL_PASSWORD loaded with value from environment variable.
api-1  | ENABLE_MAGIC_LINK_LOGIN loaded with value from environment variable.
api-1  | GOOGLE_CLIENT_ID loaded with value from environment variable.
api-1  | GITHUB_CLIENT_ID loaded with value from environment variable.
api-1  | GITHUB_CLIENT_SECRET loaded with value from environment variable.
api-1  | EMAIL_HOST loaded with value from environment variable.
api-1  | EMAIL_HOST_USER loaded with value from environment variable.
api-1  | EMAIL_HOST_PASSWORD loaded with value from environment variable.
api-1  | EMAIL_PORT loaded with value from environment variable.
api-1  | EMAIL_FROM loaded with value from environment variable.
api-1  | EMAIL_USE_TLS loaded with value from environment variable.
api-1  | EMAIL_USE_SSL loaded with value from environment variable.
api-1  | OPENAI_API_KEY loaded with value from environment variable.
api-1  | GPT_ENGINE loaded with value from environment variable.
api-1  | UNSPLASH_ACCESS_KEY loaded with value from environment variable.
api-1  | Checking bucket...
api-1  | Bucket 'uploads' does not exist. Creating bucket...
api-1  | Bucket 'uploads' created successfully.
api-1  | Public read access policy set for bucket 'uploads'.
api-1  | Cache Cleared
api-1  | [2024-05-02 03:56:01 +0000] [1] [INFO] Starting gunicorn 21.2.0
api-1  | [2024-05-02 03:56:01 +0000] [1] [INFO] Listening at: http://0.0.0.0:8000 (1)
api-1  | [2024-05-02 03:56:01 +0000] [1] [INFO] Using worker: uvicorn.workers.UvicornWorker
api-1  | [2024-05-02 03:56:01 +0000] [25] [INFO] Booting worker with pid: 25
api-1  | [2024-05-02 03:56:03 +0000] [25] [INFO] Started server process [25]
api-1  | [2024-05-02 03:56:03 +0000] [25] [INFO] Waiting for application startup.
api-1  | [2024-05-02 03:56:03 +0000] [25] [INFO] ASGI 'lifespan' protocol appears unsupported.
api-1  | [2024-05-02 03:56:03 +0000] [25] [INFO] Application startup complete.

```

To exit this, use `CTRL+C` and then you will land on to the main-menu with the list of actions.

Similarly, you can view the logs of other services.

---

### Backup Data (Docker Compose)

There would a time when you might want to backup your data from docker volumes to external storage like S3 or drives.

The services must be **running**: the backup copies data out of the running `plane-db`, `plane-minio`, `plane-mq` and `plane-redis` containers.

Lets again run the `./setup.sh` command. You will again be prompted with the below options. This time select `7` to Backup the data.

```bash
Select a Action you want to perform:
   1) Install
   2) Start
   3) Stop
   4) Restart
   5) Upgrade
   6) View Logs
   7) Backup Data
   8) Migrate Object Storage (MinIO -> SeaweedFS)
   9) Exit

Action [2]: 7
```

In response, you can find the backup folder

```bash
Backing up plane-db data...
Copying plane-db data directory...
Successfully backed up pgdata data
Backing up plane-minio data...
Copying plane-minio data directory...
Successfully backed up object-storage data
Backing up plane-mq data...
Copying plane-mq data directory...
Successfully backed up rabbitmq_data data
Backing up plane-redis data...
Copying plane-redis data directory...
Successfully backed up redisdata data

Backup completed successfully. Backup files are stored in /....../plane-app/backup/20240502-1120
```

Unattended: `./setup.sh backup`.

> **Keep `plane.env` with the backup.** Copy `plane-app/plane.env` into the backup
> folder with `install -m 600 plane-app/plane.env plane-app/backup/<folder>/plane.env`
> (a plain `cp` gives the copy the umask's mode) and store them together, protected
> like a password. The backup folder is mode `700` and each archive `600`: the archives hold
> data written with its database and RabbitMQ passwords, its object-storage key
> pair, and its `SECRET_KEY`, which encrypts settings saved in God Mode. A new
> install generates new values, which cannot open the restored data.
>
> The backup copies the data directories of the running services. Take it when
> nobody is using the instance, so no write lands half-way through the copy.
>
> **The database copy is a file copy, not a dump.** `setup.sh backup` runs
> `docker cp` on `/var/lib/postgresql/data` while Postgres is running, then packs
> the copy. Postgres keeps writing its files during the copy (checkpoints,
> autovacuum), and a file-level copy taken that way is not guaranteed to be
> consistent: a restore may need crash recovery, or may not start. It cannot be
> taken with the services stopped either: `./setup.sh stop` removes the
> containers, and the backup then fails with `container not found`. To lower the
> risk, stop the services that write to the database first and leave the data
> services running, and keep a `pg_dump` next to the archives, which is
> consistent on its own:
>
> ```bash
> cd plane-app
> compose() { docker compose -f docker-compose.yaml --env-file plane.env "$@"; }
> compose stop proxy web space admin live api worker external-worker import-worker mail-worker beat-worker
> cd .. && ./setup.sh backup && cd plane-app
> # Over the local socket, which needs no password; the users are POSTGRES_USER
> # and POSTGRES_DB from plane.env (plane by default).
> ( umask 077 && compose exec -T plane-db pg_dump -h /var/run/postgresql -U plane -d plane \
>     --format=custom > backup/<folder>/plane.dump )
> cd .. && ./setup.sh start
> ```
>
> Restore the dump with `pg_restore --clean --if-exists` into a running
> `plane-db` of the same release if the archived data directory does not start.

---

### Restore Data (Docker Compose)

When you want to restore the previously backed-up data, follow the instructions below.

1. Make sure that Hangar-CE is installed, started, and then stopped. This ensures that the Docker volumes are created. The restore script needs `jq` installed to check that Hangar is stopped.
   Put the `plane.env` saved with the backup back in `plane-app/` before you start it again: the restored
   data only opens with the passwords and keys it was written with.

1. Download the restore script using the command below. We suggest downloading it in the same folder as `setup.sh`.

   ```bash
   curl -fsSL -o restore.sh https://github.com/szymczag/hangar/releases/download/hangar-v0.9.22/restore.sh
   chmod +x restore.sh
   ```

1. Execute the command below to restore your data.

   ```bash
   ./restore.sh <path to backup folder containing *.tar.gz files>
   ```

   As an example, for a backup folder `/opt/plane-selfhost/plane-app/backup/20240722-0914`, expect the response below:

   ```bash
   --------------------------------------------
    ____  _                          /////////
   |  _ \| | __ _ _ __   ___         /////////
   | |_) | |/ _` | '_ \ / _ \   /////    /////
   |  __/| | (_| | | | |  __/   /////    /////
   |_|   |_|\__,_|_| |_|\___|        ////
                                    ////
   --------------------------------------------
   Project management tool from the future
   --------------------------------------------
   Found /opt/plane-selfhost/plane-app/backup/20240722-0914/pgdata.tar.gz
   .....Restoring plane-app_pgdata
   .....Successfully restored volume plane-app_pgdata from pgdata.tar.gz

   Found /opt/plane-selfhost/plane-app/backup/20240722-0914/redisdata.tar.gz
   .....Restoring plane-app_redisdata
   .....Successfully restored volume plane-app_redisdata from redisdata.tar.gz

   Found /opt/plane-selfhost/plane-app/backup/20240722-0914/object-storage.tar.gz
   .....Restoring plane-app_object-storage
   .....Successfully restored volume plane-app_object-storage from object-storage.tar.gz


   Restore completed successfully.
   ```

1. Start the Hangar instance using `./setup.sh start`.

   `restore.sh` exits with an error, and does not report success, when any volume
   fails to restore; do not start Hangar on that data. The archives hold files
   owned by whoever took the backup, so `restore.sh` gives the object-storage
   volume to `1000:1000`, the user SeaweedFS runs as; the database, Valkey and
   RabbitMQ take their files back themselves when they start.

   Background tasks that were waiting when the backup was taken run after the
   start, so an email or a webhook request sent since then can go out a second
   time. Tasks that were waiting on 0.9.15 or older do not run. If that
   installation had gone back from a newer release, its backup can still hold tasks
   from the newer one, and these run when you restore onto a newer release.

   A backup taken before the move to SeaweedFS contains `uploads.tar.gz` (MinIO
   format). It restores into `plane-app_uploads`; run
   `./setup.sh migrate-storage` afterwards to copy it into SeaweedFS (see
   [Object storage: MinIO to SeaweedFS](#object-storage-minio-to-seaweedfs)).

**Restoring on a new host.** `setup.sh` generates new database and RabbitMQ
passwords for a deployment that has no volumes yet, so restore the volumes
before the installer runs, in this order:

```bash
mkdir -p plane-app
install -m 600 /path/to/backup/plane.env plane-app/plane.env
for volume in pgdata redisdata object-storage rabbitmq_data; do
  docker volume create "plane-app_${volume}"
done
./restore.sh /path/to/backup
./setup.sh --yes install   # keeps the passwords of the restored volumes
./setup.sh --yes start
```

The install takes the release named by `APP_RELEASE` in the restored
`plane.env`, the one the backup was taken on, which is what rolling back an
upgrade needs. To restore onto a newer release instead, run the install with
`HANGAR_RELEASE=vX.Y.Z`; its migrations then run on the restored data as they do
on an upgrade. The qualification restores onto the new release this way.

---

### Object storage: MinIO to SeaweedFS

The bundled S3-compatible storage (`plane-minio`) now runs
[SeaweedFS](https://github.com/seaweedfs/seaweedfs) instead of MinIO. MinIO no
longer publishes community images: the pinned image can no longer be pulled
anonymously, so new installs could not start their storage at all.

The service keeps its name and port (`plane-minio:9000`), so `plane.env`, the
proxy and external S3 settings are unchanged. Uploads now live in the
`plane-app_object-storage` volume. SeaweedFS cannot read MinIO's on-disk
format, so an existing install has to copy its uploads across **once**.

**What happens on upgrade.** `./setup.sh upgrade` stops the stack, downloads
the release and, when it finds the old `plane-app_uploads` volume, runs
`migrate-object-storage.sh`. The script:

1. starts a temporary MinIO-compatible reader on the old volume (the MinIO
   image already cached on the host, or the `pgsty/silo` MinIO fork when it is
   not) and a temporary SeaweedFS on the new volume;
2. copies every bucket with rclone and then compares every object's content;
3. marks the new volume as migrated only when every bucket verified.

The old volume is never modified or deleted. Until the migration has
finished, `./setup.sh start` refuses to start rather than serve an empty
object store.

**Running it yourself.** With the stack stopped:

```bash
./setup.sh migrate-storage
# or directly, e.g. for a non-default project name or Podman:
CONTAINER_CLI=podman ./plane-app/migrate-object-storage.sh \
  --project plane-app --env-file ./plane-app/plane.env
```

`--check` only reports (exit code `0` = nothing pending, `3` = migration
pending). Re-running after a successful migration is a no-op.

**Rolling back.** Restore the archived compose file from
`plane-app/archive/` and start the stack; it uses `plane-app_uploads`
again. Uploads made after the migration exist only in
`plane-app_object-storage`.

**Removing the old data.** Once uploads work in the upgraded install:

```bash
docker volume rm plane-app_uploads
```

**External S3.** If `plane-minio` is disabled because the install uses
external S3 storage, nothing needs migrating; set
`SKIP_OBJECT_STORAGE_MIGRATION=1` if an unused `plane-app_uploads` volume is
still present.

With `USE_MINIO=0` the `plane-minio` service stays idle: it logs that external
storage is in use, starts no storage, opens no port and reports healthy, and the
proxy no longer routes `/<bucket>` to it. Earlier releases ran it anyway, on the
`access-key` / `secret-key` template pair when the `AWS_*` values were empty,
and served it on the application's origin. Removing the service from the compose
file is no longer necessary. Set `USE_MINIO=1` again to use the bundled storage.

**Docker Swarm.** Volumes are node-local. `swarm.sh upgrade` removes the
stack and stops when the node still holds `<stack>_uploads`; run
`migrate-object-storage.sh --project <stack> --env-file <plane.env>` on that
node, then deploy the stack again.

---

<details>
   <summary><h2>Upgrading from v0.13.2 to v0.14.x</h2></summary>

This is one time activity for users who are upgrading from v0.13.2 to v0.14.0

As there has been significant changes to Self Hosting process, this step mainly covers the data migration from current (v0.13.2) docker volumes from newly created volumes

> Before we begin with migration, make sure your v0.14.0 was started and then stopped. This is required to know the newly created docker volume names.

Begin with downloading the migration script using below command

```

curl -fsSL -o migrate.sh https://raw.githubusercontent.com/makeplane/plane/master/deployments/cli/community/migration-0.13-0.14.sh

chmod +x migrate.sh

```

Now run the `./migrate.sh` command and expect the instructions as below

```
******************************************************************

This script is solely for the migration purpose only.
This is a 1 time migration of volume data from v0.13.2 => v0.14.x

Assumption:
1. Postgres data volume name ends with _pgdata
2. Minio data volume name ends with _uploads
3. Redis data volume name ends with _redisdata

Any changes to this script can break the migration.

Before you proceed, make sure you run the below command
to know the docker volumes

docker volume ls -q | grep -i "_pgdata"
docker volume ls -q | grep -i "_uploads"
docker volume ls -q | grep -i "_redisdata"

*******************************************************

Given below list of REDIS volumes, identify the prefix of source and destination volumes leaving "_redisdata"
---------------------
plane-app_redisdata
v0132_redisdata

Provide the Source Volume Prefix :
```

**Open another terminal window**, and run the mentioned 3 command. This may be different for users who have changed the volume names in their previous setup (v0.13.2)

For every command you must see 2 records something like shown in above example of `redisdata`

To move forward, you would need PREFIX of old setup and new setup. As per above example, `v0132` is the prefix of v0.13.2 and `plane-app` is the prefix of v0.14.0 setup

**Back to original terminal window**, _Provide the Source Volume Prefix_ and hit ENTER.

Now you will be prompted to _Provide Destination Volume Prefix_. Provide the value and hit ENTER

```
Provide the Source Volume Prefix : v0132
Provide the Destination Volume Prefix : plane-app
```

In case the suffixes are wrong or the mentioned volumes are not found, you will receive the error shown below. The image below displays an error for source volumes.

![Migrate Error](images/migrate-error.png)

In case of successful migration, it will be a silent exit without error.

Now its time to restart v0.14.0 setup.

</details>
