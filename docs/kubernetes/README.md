# Deploy Hangar on Kubernetes

Hangar publishes a Helm chart for Kubernetes at:

```text
oci://ghcr.io/szymczag/charts/hangar
```

The current release is `0.9.23`. It is a stable Hangar release for Docker
Compose, Docker Swarm and the all-in-one image. On Kubernetes it is qualified
for evaluation on AMD64 clusters only and is not yet a supported production
release. `0.9.20` changed the database with one migration, which also runs when
you upgrade to `0.9.23` from an older release; read [Release
identity](#release-identity) before you upgrade or roll back.

> [!IMPORTANT]
> Do not use the upstream Plane `plane-ce` chart for Hangar. It does not contain
> the Hangar images, configuration contract, security controls, or release
> evidence described here.

## Choose a deployment profile

| Profile      | Use it for                                           | Stateful services                                                       | Current status                      |
| ------------ | ---------------------------------------------------- | ----------------------------------------------------------------------- | ----------------------------------- |
| `evaluation` | Labs, demonstrations, and compatibility testing      | Bundled single-replica PostgreSQL, Valkey, RabbitMQ, and object storage | Live-qualified on AMD64             |
| `production` | Durable installations with operator-managed services | External PostgreSQL, Valkey, RabbitMQ, and S3-compatible storage        | Available for review, not supported |

Both profiles use a dedicated private object-storage bucket for temporary import
sources. The chart passes that bucket only to the API and import-capable workers; it never adds
the bucket to public Ingress or Gateway routes. Operators must keep anonymous
access disabled. See [configuration](configuration.md#external-object-storage).

Live PDF export never hands document-provided URLs or paths to the renderer.
It resolves and validates image destinations, pins each connection to the
validated address, revalidates every redirect, bounds and re-encodes the image,
and renders only the resulting local data URI. Public object-storage URLs work
without extra configuration. If a deployment intentionally returns a private
storage hostname in presigned URLs, list that exact hostname under
`live.pdfAssetAllowedHosts`; do not use broad domain or network exceptions.

The Live shared secret is also consumed by the general worker for the
authenticated `/convert-document/` server-to-server call, and by the external
worker for the descriptions of copied projects. Rotating it therefore requires a
coordinated restart of Live and both worker Deployments.

The web frontend receives the Live origin and `VITE_LIVE_BASE_PATH=/live`
through its generated, non-cacheable runtime `config.js`. The published images
compile in no origin, so outside the chart (Compose, Swarm and the AIO image)
the frontends reach the API, Live, Spaces and God Mode on the page's own origin;
before rc.72 they carried the chart's placeholder `https://hangar.example.com`
instead, which only the chart replaced. Collaboration
WebSockets therefore use `/live/collaboration`, matching the chart proxy route
and the Live service. Published images also bake `/live` as a fallback, so a
missing runtime file cannot silently move collaboration traffic to the root.

Start with the [evaluation installation tutorial](evaluation-install.md) to
exercise the released chart. Use the [production installation guide](production-install.md)
only to review and help qualify the production profile.

The tutorial installs stable `0.9.23`; the [chart
README](../../charts/hangar/README.md) names the same versions and rollback
targets. Each guide renders the chart with `helm template` before installing it
and passes the target cluster's version with `--kube-version`: without a cluster
connection Helm checks the chart's `kubeVersion` range (`>=1.30.0-0 <1.37.0-0`)
against its own default, and Helm 4.3 defaults to Kubernetes 1.37, which is
outside that range.

## Compatibility

The `0.9.23` qualification boundary is:

| Item                   | Qualified boundary                                               |
| ---------------------- | ---------------------------------------------------------------- |
| Kubernetes             | 1.30 through 1.36, including 1.36.2                              |
| Helm                   | 4.2                                                              |
| Inherited Plane source | `v1.4.0` (`917b23a6`) with the `v1.5.3` changes absorbed         |
| Node architecture      | `linux/amd64`                                                    |
| Pod Security Admission | Restricted                                                       |
| Ingress                | TLS-enabled controller with WebSocket support                    |
| Networking             | A CNI that enforces `NetworkPolicy`                              |
| Storage                | A default `StorageClass`, or explicit evaluation storage classes |

The backend, the editor and the live server are also converged with upstream
`v1.5.0`. God Mode, the instance admin console, and Spaces, which serves the
published boards, use the upstream `v1.5.0` design. The web app loads the
upstream `v1.5.0` design tokens, and every screen, including the
notifications, the profile pages and Hangar's capacity, work item type,
workshop and import screens, uses the `v1.5.0` components. The editor's own
toolbar, menus, popovers, tables, image controls, code block and callout
colour picker use them too, in the web app and in Spaces, and the `v1.4`
component libraries are no longer part of the source.

The chart does not install an ingress controller, cert-manager, a CNI, a CSI
driver, an external secret operator, or observability infrastructure.

## Secure email delivery

Secure email delivery is disabled by default. When `mail.enabled=true`, the
chart adds a dedicated `mail-worker` for Amazon SES API delivery, feedback
processing, audit receipts, suppression handling, and optional OpenPGP
encryption. The workload is isolated from the general workers and is the only
application pod that receives the mail service account or optional SES and SQS
credentials. OpenPGP notifications are encrypted to the recipient before
durable storage, while unencrypted account messages are submitted directly
and retain receipt metadata only.

Before enabling it, an operator must provide a verified SES identity, DKIM and
DMARC DNS records, production SES access, configuration sets, an SNS topic, an
SQS queue, and least-privilege IAM. A `hangar-mail` Secret is needed only for
the optional static AWS credential fallback; workload identity requires no
mail Secret values. The chart does not create or validate those AWS resources.

Use the [configuration reference](configuration.md#secure-email-delivery) for
the Helm values and Secret contract. Follow the
[Amazon SES operations guide](../aws-ses-email-operations.md) for provisioning,
rollout, deliverability monitoring, suppression recovery, and incidents. The
[email security model](../email-delivery-and-openpgp.md) explains data handling,
retention, and OpenPGP policy.

## Content-Security-Policy

The web, admin and space images send a Content-Security-Policy of their own, and
`contentSecurityPolicy.reportOnly` now defaults to `false`: the policy is
enforced, and violations are reported to the API, which logs them as
`Content-Security-Policy violation`. Set it to `true` to watch reports without
blocking anything, for example while adding an origin.

Two rules decide whether a deployment needs anything else:

- **Images are this instance's own.** The chart adds the object-storage origin
  itself; `contentSecurityPolicy.imgSrc` is only for storage served from a
  further origin of yours. An image a description points at on another host is
  not loaded, and a profile picture from an identity provider is copied into
  object storage at sign-in. For rows written before this release, run
  `python manage.py localize_external_images` (reports first, then `--apply`)
  in an API pod.
- **Sign-in posts to the API, which answers with a redirect.** Chrome checks
  `form-action` on that redirect, so `hangar.publicOrigin` and the base URLs
  must be the origins users actually open, or the form is refused and sign-in
  silently does nothing.

The object-storage origins the chart adds follow how the API presigns, not
only `externalServices.objectStorage.pathStyle`. The API always presigns
against an endpoint (`publicEndpoint`, else `endpoint`), and with an endpoint
the published API image's botocore 1.34 signs path-style URLs on that
endpoint's origin, for example `https://s3.example.com/hangar/...`, even when
`pathStyle` is `false`. The chart therefore always allows the endpoint origin
in `img-src`, `connect-src` and `media-src`. While `pathStyle` is `false` it
also allows the bucket's virtual-hosted origin, `https://hangar.s3.example.com`,
so a change to virtual-hosted addressing does not break uploads; that second
origin is left out when the endpoint host is an IP address or the bucket name is
not a single DNS label (for example, it contains a dot). Before this fix a
production install with `pathStyle: false` allowed only the virtual-hosted
origin, so browser uploads and stored images were blocked by the policy. Both
origins belong to the configured bucket's storage; nothing else is added.
Evaluation mode is unchanged and allows the application's own origin, which
routes the bucket path.

Trusted Types keep their own switch, `contentSecurityPolicy.trustedTypes`, which
stays at `report`. See
[content-security-policy.md](../content-security-policy.md).

### Embedding published boards

`contentSecurityPolicy.spaceFrameAncestors` (default `'self'`) says who may
frame a published Spaces board. The schema accepts `'self'`, `'none'` on its
own, or `https://host[:port]` origins with a port from 1 to 65535, separated
by single spaces. A host may start with a `*.` wildcard label followed by at
least two more labels, as in `https://*.intranet.example.com`; the domain after
`*.` must be one you control, because every host under it may then frame your
boards (`https://*.co.uk` passes the schema and would let any `.co.uk` site in).
`helm install` and `helm upgrade` refuse any other value -- a semicolon, comma,
other quoted keyword, `http://` origin, path, tab, line break, uppercase
keyword or out-of-range port -- before anything is applied. Up to `0.7.0` the
chart accepted any string here, so an upgrade from `0.7.0` or earlier with such
a value fails the same way until the value is corrected.

The space server checks the list again at startup. It accepts a superset of the
schema's grammar (any ASCII whitespace as separator, keywords in any case,
leading zeros in a port), so every value the schema admits is accepted there
too. A value that fails there -- one set outside the chart, for example -- is
replaced by `'self'` as a whole, and the server logs one warning naming up to
ten rejected tokens.

The list applies to board pages only. Every other Spaces page (sign-in, not
found, errors) sends `frame-ancestors 'self'` in its Content-Security-Policy
(`'none'` when the list is `'none'`) together with `X-Frame-Options:
SAMEORIGIN` (`DENY`), so another site can frame a board but not the sign-in
page. The sign-in view shows no email, password or code field when it is
displayed inside a frame, only a button that opens sign-in in a new tab. The
other sign-in actions on a
framed board either open a new tab the same way, with no opener and no
referrer, or are disabled or hidden.

An embedding page that sandboxes its `<iframe>` must allow that new tab:
include `allow-popups` (the tab can open) and `allow-popups-to-escape-sandbox`
(the tab is not sandboxed itself, which sign-in needs for its cookies and
scripts) in the `sandbox` attribute. Without `allow-popups` the button does
nothing; without `allow-popups-to-escape-sandbox` the tab opens but stays
sandboxed, and sign-in may fail in it.

Files the space server serves from its build (`/spaces/assets/*`, favicons,
the web manifest) now send `X-Content-Type-Options: nosniff` and
`Referrer-Policy: strict-origin-when-cross-origin`, with their cache headers
unchanged. The space container adds them itself, so this works with any
Ingress controller or Gateway and needs no proxy configuration.

## Evaluation object storage

The evaluation profile's bundled SeaweedFS (`evaluationObjectStorage`) now runs
`docker.io/chrislusf/seaweedfs:4.48` (amd64 digest
`sha256:aba492e2a4e4c90bff795745e8e660affa1f09e7650f5981bd7bccd1a06cd931`,
previously 4.39) and is hardened inside the Pod rather than only by
NetworkPolicy:

- **Filer and volume servers require signed requests.** `weed mini` runs the
  master, volume, filer and S3 servers in one process. The filer (`8888`) and
  volume (`8080`/`9340`) HTTP ports otherwise serve and accept bucket contents
  without S3 credentials. The container now generates JWT signing keys at each
  start (they never leave the process and are not stored in a Secret), so those
  ports answer `401` to unsigned reads and writes. Only the authenticated S3
  port, `8333`, reaches objects. This holds even where NetworkPolicies are
  disabled (`networkPolicy.enabled=false`) or the CNI does not enforce them.
- **Telemetry, the admin UI and WebDAV are off.** SeaweedFS reports anonymous
  cluster statistics by default; the egress policy already blocked that, and
  now the server no longer tries. The unauthenticated admin UI and WebDAV
  server are not started.

The S3 Service, port, credentials Secret, buckets and PVC are unchanged; no
values change is needed. `helm upgrade` rolls the StatefulSet once, and objects
on the existing PVC remain available. Rolling back to the previous chart
restores 4.39 on the same data. Only the S3 port was ever exposed through the
Service, Ingress or Gateway, so clients are unaffected.

To confirm the hardening on a running install:

```bash
pod=$(kubectl -n <namespace> get pod -l app.kubernetes.io/name=evaluationObjectStorage -o name)
kubectl -n <namespace> exec "$pod" -- curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8888/buckets/
# 401
```

Production installs use external object storage and are not affected.

## Todoist import isolation

Todoist imports are disabled by default. Setting `todoistImports.enabled=true`
exposes the administrator workflow and renders a dedicated `import-worker` that
consumes only the `imports` Celery queue. General and mail workers cannot consume
import jobs. The import worker receives the private object-storage credentials,
uses the same Restricted-compatible security context and egress policy as other
API workloads, and has explicit concurrency, prefetch, resource, replica, and
optional PDB settings.

The API applies independent user/workspace preview and execute throttles. Hard
PostgreSQL admission budgets serialize concurrent user/workspace jobs, active
workspace source bytes, and accepted workspace rows in a 24-hour window. The
chart schema rejects malformed rates and unsafe numeric ranges, while application
startup rejects invalid environment values. Enabling imports therefore requires
the private bucket, Valkey-backed throttling, PostgreSQL migrations, RabbitMQ,
the import worker, and the single Beat scheduler to be healthy together. See the
[configuration reference](configuration.md#todoist-import-admission-and-worker)
and [operations runbook](operations.md#operate-todoist-imports).

## Client IP and rate limiting

The API throttles unauthenticated requests, sign-in, sign-up, magic-link, password
and email change requests, and the God Mode second factor per client IP, which
it reads from `X-Forwarded-For`. Set `application.numProxies` to the
number of proxies that append to that header: `1` when clients reach the
ingress controller or Gateway directly, plus one for each HTTP load balancer or
CDN in front of it. The chart renders it as `NUM_PROXIES` in the API ConfigMap.
The default, `null`, keeps the previous behaviour, in which the whole header is
the client identity; behind a proxy that appends to a client-supplied header, a
client can then change its throttle identity by sending its own `X-Forwarded-For`. See the
[configuration reference](configuration.md#client-ip-for-rate-limits).

From chart `0.9.15`, two values exist for requests without a session:

```yaml
application:
  anonRateLimit: 30/minute
  instanceRateLimit: 300/minute
```

`application.instanceRateLimit` renders as `INSTANCE_RATE_LIMIT`. It limits what
every page load reads: the instance information (`GET /api/instances/`), which
counts for signed-in people too, and the maintenance notice
(`GET /api/maintenance/`), which counts only for signed-out ones.
`application.anonRateLimit` renders as `ANON_RATE_LIMIT` and limits the other
requests without a session. Before, page loads spent that budget too, and the
31st in a minute from one address showed "Hangar didn't start correctly".

People behind one public address share both budgets. Over the page load limit the
web app now says that there were too many requests and opens by itself once the
limit allows it, usually within a minute. If that happens in normal use, first
check `application.numProxies`: a value that is too low puts everybody on one
address. Then raise `application.instanceRateLimit`. Both answers are cached, so
a higher limit adds little load.

The upgrade needs no change to the values. With `--reuse-values`, which keeps
the old set without the two new values, the chart passes empty strings, and the
API reads an empty string as the default, not as "no limit". A chart up to
`0.9.14` refuses the two values, so remove them from your values file before you
go back to one, and do not use `--reuse-values` then, which carries them over.

## Unbound-image sweep and work item export rate

The chart sets the API's daily unbound-image sweep and its per-user work item
export limit from two values:

```yaml
application:
  unboundImageSweep: dry-run # "off", dry-run or "on"
  issueExportRateLimit: 10/hour
```

`application.unboundImageSweep` renders as `UNBOUND_IMAGE_SWEEP`. Every day
at 04:30 UTC the scheduler starts the sweep, which looks at description images
uploaded more than 30 days ago that are bound to no work item, draft, comment
or page, and keeps every one that any stored text of its workspace still
embeds. For the others:

- `"off"`: the task does nothing;
- `dry-run`, the default: it deletes nothing and only logs each image it would
  delete (`assets:unbound-sweep-candidate`, with its id, object key, workspace
  and age);
- `"on"`: it deletes the record and the stored file, and logs each one
  (`assets:unbound-swept`).

Each run also logs a summary (`assets:unbound-sweep`). Review the dry-run lines
in the worker logs before you set `"on"`; deleted images stay deleted. Quote
`"on"` and `"off"` in a values file, because YAML reads them unquoted as
booleans, which the schema refuses. The schema accepts only the three values
above; the API refuses anything else at startup.

`application.issueExportRateLimit` renders as `ISSUE_EXPORT_RATE_LIMIT`, the
number of work item exports each user may start, in DRF rate syntax: a count
from 1 to 999999 and a period read by its first letter (`s`, `m`, `h` or `d`),
such as `10/hour`, `10/h` or `100/day`. The schema refuses anything the API
would refuse at startup. The same cap of 999999 applies to every rate value of
the chart, `application.apiKeyRateLimit` included, and the API refuses a larger
count in any rate variable at startup.

Both go into the API ConfigMap, which the API, every worker, the scheduler and
the migrator read, so they all run with the same values. The defaults are the
API's own, and chart `0.9.3` and earlier set neither, so an upgrade with
unchanged values only adds the two keys. Because the ConfigMap's checksum is a
Pod annotation, that upgrade, and any later change to either value, restarts
the API, Live, worker and scheduler Pods. See the
[configuration reference](configuration.md#unbound-image-sweep-and-work-item-export-rate)
and [Secure file uploads](../secure-file-uploads.md) for the sweep's rules and
bounds.

A work item export's download link is signed for
`externalServices.objectStorage.region` (rendered as `AWS_REGION`) when
`pathStyle` is `false`; Hangar `0.9.8` (chart `0.9.8`) and earlier signed it
for boto3's default region there, which storage in another region refuses. The chart renders
`MINIO_ENDPOINT_SSL` from the scheme of `endpoint`. It forces https only on the
`WEB_URL` fallback for presigned URLs, which the chart never reaches because it
always renders `AWS_S3_PUBLIC_ENDPOINT_URL` (`publicEndpoint`, else `endpoint`).

## Database error logging

PostgreSQL logs a failed statement with its text and, for a constraint
violation, the values of the rejected row. Either can hold a password hash or
personal data. Hangar's database must therefore log errors without them:

| Setting                   | Value   | Effect                                                    |
| ------------------------- | ------- | --------------------------------------------------------- |
| `log_min_error_statement` | `panic` | The text of a failed statement is not logged              |
| `log_error_verbosity`     | `terse` | `DETAIL`, `HINT`, `QUERY` and `CONTEXT` lines are omitted |

The error message itself, including the name of a violated constraint, is still
logged. To debug a database error, operators may lift `log_min_error_statement` and `log_error_verbosity` temporarily, then restore `panic` and `terse`.

- **Evaluation profile.** The bundled PostgreSQL starts with both settings as
  server command-line options (`evaluation-postgresql.args` in the chart
  values). Command-line options take precedence over `postgresql.conf` and
  `ALTER SYSTEM`, so the settings apply to new installations and to existing
  volumes after `helm upgrade` restarts the PostgreSQL pod. Removing them from
  the values restores the PostgreSQL defaults (`error` and `default`).
- **Production profile.** The chart deploys no PostgreSQL. Set both values in
  the server configuration of the external database: `postgresql.conf`, the
  managed service's parameter group or flags, or `ALTER SYSTEM SET` followed by
  `SELECT pg_reload_conf()`. Both are superuser settings and take effect on
  reload. See
  [Provision external services](production-install.md#2-provision-external-services).

Sign-in and sign-out also write only their own columns of the user row, never
the password column, so a failed sign-in write cannot carry the password hash
in its statement. A filter on every log handler of the API and the workers,
Celery's own handler and its task failure lines included, reduces a database
error that reaches logging as an exception to its type and the constraint,
table and column it concerns, with the stack frames; its message and `DETAIL`
line, which quote row values, are not logged.
A logger the configuration does not name and that is created after Django
configures logging, such as botocore's, urllib3's or a Hangar module's own,
writes through
the same filtered handler at `WARNING` and above. A handler filter sees only exception
objects, so text the API builds from a caught database error renders it by the
same rule: a log message, the message of an exception raised from it, and a
value stored on a record: a project copy's errors, which the web app shows,
an export's failure reason, an email notification's last error and a work item
link's fetch error. The API renders no
traceback text of its own for such an error. A test checks the API code for
this: in every handler that can catch a database error, a log call may pass the
exception object itself, its type or its redacted form; the arguments of a
raised exception, a returned value, the arguments of a response, an attribute
or key assignment, the values passed to `setattr`, `append`, `extend`,
`insert`, `bulk_create` and `bulk_update`, and the keywords of a constructor
and of `create`, `update`, `get_or_create` and `update_or_create` calls may use
only its type or redacted form; and the handler may not call `traceback` to
render it. Text derived from the exception, through a variable or a loop over
its arguments included, counts as the exception. A function of the API that
the handler passes the exception or such text to is held to the same rules,
its return value excepted, one call deep. The stored fields named above have
their own tests.

## PostgreSQL JIT compilation

PostgreSQL compiles a query just in time (JIT) when its estimated cost is high
enough, and this is on by default. The work item list and board queries pass
that threshold once a project has roughly 700 to 1,100 work items, depending on
the data, and PostgreSQL then compiles them again on every request, which takes
longer than running them. Hangar's database should therefore run with
`jit = off`.

- **Evaluation profile.** In charts after `0.9.12`, `evaluation-postgresql.args`
  also contains `-c jit=off`. The changed argument makes `helm upgrade` restart
  the evaluation PostgreSQL Pod once, so the API is without its database until
  the Pod is ready. The option applies to existing volumes too; no data changes.
  Helm replaces a list as a whole, so if your values set
  `evaluation-postgresql.args`, add `-c` and `jit=off` to them yourself.
  Removing the two arguments restores the PostgreSQL default (`on`).
- **Production profile.** The chart deploys no PostgreSQL. Set the option for the
  role in `DATABASE_URL`; the role may do this for itself, without superuser
  rights:

  ```sql
  ALTER ROLE <role> SET jit = off;
  ```

  It applies to new connections only, so restart the API, worker and scheduler
  Pods afterwards. A connection pooler has to open new server connections as
  well. `jit = off` in the server configuration works too.

Do not set it through `DATABASE_URL` (`?options=-c%20jit%3Doff`) behind
PgBouncer: PgBouncer refuses every connection with `unsupported startup
parameter in options: jit`, and with `ignore_startup_parameters = options` it
drops the option and JIT stays on.

To check, connect as that role and run `SHOW jit;`, which must return `off`.

## API database connections

From chart `0.9.14`, each API worker process keeps database connections
open and reuses them. Before, every request opened its own and closed it again,
without a limit on how many were open at once. `api.databasePoolSize` (default
`20`) is the most connections one worker opens to one database. The chart renders
it as `API_DATABASE_POOL_SIZE` for the API only. The workers, the scheduler and
the migrator still connect without a pool.

```text
API connections = api.gunicornWorkers x api.databasePoolSize
```

That is 40 with the default two workers, and up to 80 while `helm upgrade`
replaces the API Pod, because the old and the new Pod run side by side. The
connections are opened as requests need them. While some of them stay unused, a
worker closes one a minute, down to one.

- **Evaluation profile.** The bundled PostgreSQL accepts 100 connections, 3 of
  them reserved for administrators. From chart `0.9.16` the workers and the
  scheduler open up to 13 with the defaults: 4 for `worker`, 4 for
  `external-worker`, 2 for `mail-worker` and 2 for `import-worker` where these
  are enabled, and 1 for the scheduler. During an upgrade the old and the new
  Pods can reach twice that, 26, next to the 80 of the API. That is 9 more than
  the database accepts, if all of them are busy at once. Up to `0.9.15` `worker`
  and `mail-worker` each open up to one per CPU core of their node, also while
  you upgrade from it. `examples/evaluation-values.yaml` in the chart therefore
  sets `api.databasePoolSize` to `10`: the API then uses 20, and up to 40 during an
  upgrade, which fits. Set it in your own evaluation values too.
- **Production profile.** Compare the sum with the `max_connections` of your
  database and with the connection limit of the role, and leave room for the
  workers, the scheduler and administrators.
- **PgBouncer.** The pool works in front of it, in transaction mode too. Its
  `max_client_conn` has to allow the connections above.
- **Too few connections.** A request that gets no connection for 10 seconds
  fails with a `500`, and the API log names `PoolTimeout`. Raise the value, or
  find out what holds the connections, for example a slow storage or sign-in
  provider. Saving a trainer's calendar selection or disconnecting Google holds
  one connection while Google answers, up to 10 seconds per call. The default
  leaves room for that; with a pool of only a few connections, some people doing
  it at once can hold up other requests. Completing an upload also holds a
  connection while the object storage checks and copies the file. When the storage
  does not answer, each call to it ends after about a minute.
- **Database restart or failover.** Requests that are using a connection at that
  moment fail. The first later request that finds a closed connection makes its
  worker replace all idle ones, so the requests after it do not fail. While the
  database is away, a request usually fails after 10 seconds. The longest wait is
  about 25 seconds: 10 for a connection, 5 for its test and 10 for a new one. A
  request that started before the database came back can still fail that way;
  later ones succeed. The API needs no restart.
- **Failover that leaves the old primary running read-only.** The connection test
  succeeds there, so the API does not notice, and changes fail on the
  connections it already has. It replaces a connection after about an hour.
  Restart the API to move it to the new primary at once.
- **Silently dropped connections.** When the database host disappears or a
  firewall forgets a connection, the API notices after 5 seconds without an
  answer from the network, or after about 20 seconds while it waits for a query.
  To change this, set `connect_timeout` (seconds), `tcp_user_timeout`
  (milliseconds), `keepalives_idle` or `keepalives_interval` (seconds) in
  `DATABASE_URL`, for example `?tcp_user_timeout=15000`.

`--set api.databasePoolSize=0` returns to a new connection for every request.

The API also loads the application once and starts its workers from it, and
replaces a worker after 10,000 to 12,000 requests instead of 1,200 to 2,200. A
worker about to be replaced asks its clients to close their connections and
answers them for another 2.5 seconds, so stopping an API Pod takes that much
longer.

## Background worker processes

A worker Pod runs as many background tasks at the same time as it has processes.
From chart `0.9.16`, these values limit them:

```yaml
worker:
  concurrency: null # one per CPU core of the node, up to 4
externalWorker:
  enabled: true
  concurrency: null # one per two CPU cores of the node, from 2 to 4
mail:
  worker:
    concurrency: null # one per CPU core of the node, up to 2
```

Before, `worker` and `mail-worker` each started one process per CPU core of the
node, whatever their resource limits. A process takes about 70 MB of memory when
idle and up to one database connection while it runs a task.
`todoistImports.worker.concurrency` stays at `2`.

- **A set number is used as it is**, per Pod. The chart renders it as
  `CELERY_WORKER_CONCURRENCY`, `EXTERNAL_WORKER_CONCURRENCY` or
  `EMAIL_WORKER_CONCURRENCY` for that worker only,
  and refuses anything but a whole number from 1 to 64.
- **CPU limits do not lower the default.** It counts the cores the container may
  run on: a CPU limit is a quota and does not change that number, an exclusive
  CPU set from the static CPU manager policy does.
- **Slow work has a worker of its own.** `external-worker` delivers webhooks, reads
  link titles, talks to Google Calendar, writes exports, copies projects and runs
  the scheduled deletes. Before, `worker` did this too, and activity, notifications
  and mail such as sign-in codes waited while its processes were busy.
- **Slow webhook receivers** no longer delay history, notifications and sign-in
  codes, but they delay other webhooks, and more than up to `0.9.15`: there are fewer
  processes for them, also on nodes with 4 cores. One receiver that never answers can
  delay all other webhooks by minutes under load, until Hangar turns the dead webhook
  off. The [`0.9.16` notes](../releases/hangar-v0.9.16.md) give measured delays.
  Exports and copies have a queue of their own in the same worker and get the next free process in
  turn, so they start within a minute or two. The default is at least 2 processes,
  so one long export does not hold up webhooks. A delivery occupies a process of
  `external-worker` until the receiver answers, for up to 90 seconds, and each
  changed field of a work item is one delivery per webhook. You need more
  processes than deliveries per second times the seconds the receiver takes.
  Raise `externalWorker.concurrency` together with its memory limit, or
  `externalWorker.replicas` to spread them over nodes.
- **More than six hours behind.** RabbitMQ moves a task that has waited for six
  hours to `worker`, also while `external-worker` runs. Then `worker` does slow
  tasks again, and activity, notifications and sign-in codes can wait for them.
  The usual cause is a webhook receiver that does not answer. Hangar turns a
  webhook off when a delivery has failed six times, and skips what is still queued
  for a webhook that is off: these deliveries are not sent later and do not appear
  in the webhook's log, only as `delivery skipped` in the log of the worker.
- **One value turns it on and off.** `externalWorker.enabled` renders the
  Deployment and `EXTERNAL_QUEUE_ENABLED` in the API ConfigMap, which fills its
  queues, `external` and `bulk`. With `false`, `worker` does everything, as
  before.
- **If no Pod reads the queue**, for example after `kubectl scale --replicas 0`,
  webhooks and exports wait. Every five minutes the log of `worker` then says how
  many wait and that no worker reads their queue. If the Pod runs but stops again,
  its own log has the reason, for example missing rights in RabbitMQ
  (`AccessRefused`). After six hours RabbitMQ
  moves each waiting task to `worker`. None is lost as long as RabbitMQ keeps its
  data, which the evaluation profile's does in its volume. With
  `externalWorker.enabled: false` from the start the queues do not exist, and this
  check then leaves two harmless `not_found` lines in the RabbitMQ log every five
  minutes.
- **Network policies of your own.** The chart's egress policy covers the new
  Pods. If you added a policy, an egress gateway rule or a firewall rule for
  `app.kubernetes.io/component: worker`, for example to reach a webhook
  receiver, add `external-worker` to it: webhooks now leave from there.
- **Memory.** With a higher number, compare about 150 MB plus 100 MB per process
  with the memory limit of the worker. Exports and copies of large projects, which
  run in `external-worker`, need more. In a test on Compose with two exports of 10,000
  work items and many webhooks, `external-worker` reached about 1,690 MB with 4
  processes and 2,630 MB with 16. The default limit of `2Gi` is too low for 16 under
  such load: raise `externalWorker.resources.limits.memory` too.

The upgrade needs no change to the values and adds one Deployment, which requests
100m CPU and 512Mi of memory. `--reuse-values` keeps the values of the old chart,
which know no `externalWorker`: the release then runs without the new worker, and
`worker` does everything. Use `--reset-then-reuse-values` to get it.

Going back to a chart up to `0.9.15` needs no step for the queue: `worker` gets
what was still waiting for `external-worker` six hours after it was queued. To
have it done before, scale `api` and `beat-worker` to 0 and wait until the
queues `celery`, `external` and `bulk` are empty; tasks in `celery` can still add
webhooks to `external`. Such a chart refuses
`mail.worker.concurrency` and ignores `worker.concurrency` and `externalWorker`,
so remove the first from your values file.

## Background tasks across an upgrade

When a release's API enqueues a background task that the previous release's
workers do not register, the workers are upgraded before the API: the current
workers are stopped before `helm upgrade`, and the new ones start on the target
image. `0.9.0`, the release that introduces `send_password_reset_email`, the
forgotten-password email, is such a release, as were its candidates
`0.9.0-rc.1` and `0.9.0-rc.2`, so stop the workers for any upgrade from `0.8.0`
or earlier to it or a later release. A worker of `0.8.0` or earlier discards the
new task and logs the whole message, including the email address.
[Workers before the API](operations.md#workers-before-the-api) gives the
commands. A rollback from such a release has the reverse problem; see
[Rolling back from a release that added a background task](operations.md#rolling-back-from-a-release-that-added-a-background-task). The compatibility task `forgot_password` stays registered until Hangar
`0.10.0`, which removes it; upgrade through a release that has both before
installing `0.10.0` or later.

`0.9.3`, like its candidate `0.9.3-rc.1`, adds one scheduled task,
`delete_unbound_images`, which the scheduler (`beat-worker`) starts once a day
and which takes no arguments. A `0.9.2` worker that receives it discards it, and the message carries no
personal data, so the workers need not be stopped for an upgrade from `0.9.2`,
and this task needs no queue drain before a rollback to `0.9.2`, `0.9.1` or
`0.9.0`. A rollback to `0.8.0` or earlier still drains the queue first, as
[Rolling back from a release that added a background task](operations.md#rolling-back-from-a-release-that-added-a-background-task)
describes. The scheduler keeps its schedule in the database and never removes an entry,
so after a rollback the older scheduler still sends `delete_unbound_images`
every day at 04:30 UTC, and an older worker discards it.
This is harmless, and it stops after the next upgrade.

`0.9.4`, like its candidates `0.9.4-rc.1` and `0.9.4-rc.2`, adds no background
task and changes no task's arguments, so the
workers need not be stopped for an upgrade from `0.9.3`, and the queue need not
be drained before a rollback to `0.9.3`.

`0.9.5`, like its candidate `0.9.5-rc.1`, adds no background task and changes
no task's arguments, so the
workers need not be stopped for an upgrade from `0.9.4`, and the queue need not
be drained before a rollback to `0.9.4`.

`0.9.6`, like its candidates `0.9.6-rc.1` and `0.9.6-rc.2`, adds no background
task and changes no task's arguments, so the workers need not be stopped for an
upgrade from `0.9.5`, and the queue need not be drained before a rollback to
`0.9.5`.

`0.9.7`, like its candidate `0.9.7-rc.1`, adds no background task and changes
no task's arguments, so the workers need not be stopped for an upgrade from
`0.9.6`, and the queue need not be drained before a rollback to `0.9.6`.

`0.9.8`, like its candidate `0.9.8-rc.1`, adds no background task and changes
no task's arguments, so the workers need not be stopped for an upgrade from
`0.9.7`, and the queue need not be drained before a rollback to `0.9.7`.

`0.9.9`, like its candidate `0.9.9-rc.1`, adds no background task and changes
no task's arguments, so the workers need not be stopped for an upgrade from
`0.9.8`, and the queue need not be drained before a rollback to `0.9.8`.

`0.9.10`, like its candidate `0.9.10-rc.1`, adds no background task and
changes no task's arguments. Its
API gives the existing work item activity task one new activity type, the
Workshop schedule history entry, which a `0.9.9` worker accepts and records
nothing for, and its daily prune task also marks expired planner holds as
released. So the workers need not be stopped for an upgrade from `0.9.9`, and
the queue need not be drained before a rollback to `0.9.9`; a history entry
still queued at the rollback is not recorded.

`0.9.11`, like its candidate `0.9.11-rc.1`, adds no background task and
changes no task's arguments, so the
workers need not be stopped for an upgrade from `0.9.10`, and the queue need
not be drained before a rollback to `0.9.10`.

`0.9.12`, like its candidate `0.9.12-rc.1`, adds no background task and
changes no task's arguments, so the workers need not be stopped for an upgrade
from `0.9.11`, and the queue need not be drained before a rollback to
`0.9.11`.

`0.9.13`, like its candidate `0.9.13-rc.1`, adds no background task and
changes no task's arguments, so the workers need not be stopped for an upgrade
from `0.9.12`, and the queue need not be drained before a rollback to
`0.9.12`.

`0.9.14`, like its candidate `0.9.14-rc.1`, adds no background task and
changes no task's arguments, so the workers need not be stopped for an upgrade
from `0.9.13`, and the queue need not be drained before a rollback to
`0.9.13`. A worker of `0.9.13` may skip the email of an invitation that is
resent while the upgrade runs; resend it once the upgrade is done.

`0.9.15`, like its candidate `0.9.15-rc.1`, adds no background task and changes
no task's arguments, and workers of `0.9.14` and `0.9.15` understand each other's
messages. So the workers need not be stopped for an upgrade from `0.9.14`, and the
queue need not be drained before a rollback to `0.9.14`. While workers of `0.9.14`
still run, they handle mentions the old way, and an invitation to a project can
get a link that does not work; create project invitations after the upgrade.

`0.9.16`, like its candidate `0.9.16-rc.1`, adds no background task and changes no
task's arguments, but it sends the slow ones to two new queues, `external` and
`bulk`, which only `external-worker` reads. The API and the workers can be replaced in any order, so
the workers need not be stopped for an upgrade from `0.9.15`: the new `worker`
still does the slow tasks that the old API queued, and tasks in the new queues wait
until `external-worker` runs. A rollback to `0.9.15` needs no queue drain: its
`worker` understands these tasks and gets those that still wait six hours after
they were queued. See [Background worker processes](#background-worker-processes)
for doing them earlier.

`0.9.17`, like its candidates, adds no background task and changes no task's
arguments, and it uses the queues of `0.9.16`. So the workers need not be stopped for an
upgrade from `0.9.16`, and the queue need not be drained before a rollback to it. Email
that waits for another attempt because the mail server was unreachable is the exception,
both after a rollback and while workers of `0.9.16` still run during the upgrade. With
`mail.enabled`, a worker of `0.9.16` that gets the next attempt of an email that was
already offered to the mail server takes it for finished, and it is lost; this includes
unencrypted work item notifications. An email whose every attempt was skipped, because the
server had been silent shortly before, is sent once. Without `mail.enabled`, that worker
sends each waiting email once, without checking that a code or an invitation is still
valid. So upgrade and go back while the mail server is reachable and no email waits, or
send the invitations again afterwards.

`0.9.23`, like its candidate, adds no background task and changes no task's arguments. The
workers need not be stopped for an upgrade from `0.9.20`, and the queue need not be drained
before a rollback to it.

`0.9.20`, like its candidate, adds no background task and changes no task's arguments. The
workers need not be stopped for an upgrade from `0.9.19`, and the queue need not be drained
before a rollback to it.

`0.9.19`, like its candidate, adds no background task and changes no task's arguments. The
workers need not be stopped for an upgrade from `0.9.18`, and the queue need not be drained
before a rollback to it.

`0.9.18`, like its candidates, adds one background task,
`plane.ext.tasks.notify_checklist_people`, which tells people about their Workshop
checklist tasks, and changes no other task's arguments. A worker of either candidate knows
it. A worker of `0.9.17` that receives it discards it and logs its name and id; the message
holds only ids and the kind of change. The tasks and their due dates are not affected, but
nobody is told about them. So the workers need not be stopped for an upgrade from `0.9.17`,
and the queue need not be drained before a rollback to it. To lose none of these
notifications, upgrade while nobody creates or moves Workshops, or stop the workers first,
as [Workers before the API](operations.md#workers-before-the-api) shows.

From `0.9.17`, every worker logs one event for a message it discards, an error that a
task does not catch itself, a time limit, a lost connection to RabbitMQ, and the reason
why it stops at the start. Each of these events appears as plain text and as JSON. It has
the task's name and id where the message has them, and the type of the error with its
stack frames. The lines leave out what can hold personal data or secrets: the task's
arguments, the body of the message and the text of the error. When RabbitMQ refuses the
connection, the line has its answer, for example `ACCESS_REFUSED`, and never the password.
A task that succeeds adds no line for this. An attempt that will be repeated is not logged
this way, only the last one. A message that `external-worker` discards appears a second
time in the log of `worker`, because RabbitMQ passes it on. A worker that starts while its
virtual host is missing tries again several times a second and logs this once a minute.

Hangar's own lines exist only as JSON, for example the one about account email that is not
sent (`Account email not sent` in the field `message`). From `0.9.17`, `worker` also
logs such a line every five minutes for each of the queues `external` and `bulk` to which
the RabbitMQ user has no rights; see [Prepare the production
profile](production-install.md).

## Live shutdown

On SIGTERM, Live stops accepting connections. It closes every collaboration
WebSocket with code 1012 (`Server restarting`), which editors treat as a lost
connection, and terminates any socket still open after 2 s. It then stores every
open document through the API and disconnects Redis, and exits 0.
`live.shutdownTimeoutSeconds` (default `50`, 3 to 300) bounds the whole
shutdown. If it has not finished by then, for example because the API is too slow
to store a document, Live logs the error and exits 1, and the editors still hold
the unsaved content and send it again when they reconnect. The chart refuses a
value that is not at least 2 s below
`podDefaults.terminationGracePeriodSeconds` (default `60`), so Live exits before
the kubelet sends SIGKILL. Raise both together if stores need longer.

Editors keep reconnecting through a Live restart: they give up only once the
connection has been lost for 60 s and at least three attempts have failed. After
that they reconnect on focus or when the network returns. During a rolling update
with two or more Live replicas (the default), editors reconnect to another Pod at
once.

Through `0.9.6`, a Live Pod with a connected editor ignored SIGTERM in practice. It
waited for its own 25 s deadline and exited 1, and editors stopped reconnecting
after about 3 s. No values change is needed: the chart sets
`LIVE_SHUTDOWN_TIMEOUT_SECONDS` in the `<fullname>-live` ConfigMap.

## Release identity

The product, chart, and Git identifiers are deliberately different:

| Identifier         | Current value                           |
| ------------------ | --------------------------------------- |
| Product version    | `v0.9.23`                               |
| Helm chart version | `0.9.23`                                |
| Git tag            | `hangar-v0.9.23`                        |
| OCI chart          | `ghcr.io/szymczag/charts/hangar:0.9.23` |

`rc.1`, `rc.2`, `rc.20`, `rc.24`, `rc.25`, `rc.28`, `rc.33`, and `rc.59` were consumed
by incomplete publication attempts. `rc.59` carried the same changes as `rc.60` and
refused publication on an unsigned tag, so nothing was published under it.
Releases `rc.31` through `rc.38` are retired
after a repository-history privacy correction and are not supported
installation, upgrade, or rollback targets. `rc.64` through `rc.67` are **not
upgrade targets for a deployment that holds a Workshop**: their migration
`ext.0037` fails there, so upgrade to `rc.68` or later instead. The `0.2.0`
release candidates are superseded by `0.2.0` and are not rollback targets.
The `0.3.0` release candidates, `0.3.0-rc.1` and `0.3.0-rc.2`, are superseded
by `0.3.0` and are not rollback targets.
The `0.4.0` release candidates, `0.4.0-rc.1`, `0.4.0-rc.2`, `0.4.0-rc.3` and
`0.4.0-rc.4`, are superseded by `0.4.0` and are not rollback targets.
The `0.5.0` release candidate, `0.5.0-rc.1`, is superseded by `0.5.0` and is
not a rollback target.
`0.6.0-rc.1` was consumed by an incomplete publication: its container images
are in GHCR, but its `live` image does not start, so the chart qualification
failed and neither the chart nor a GitHub Release was published. Do not deploy
its images; it is neither an upgrade nor a rollback target.
The `0.6.0` release candidate that was published, `0.6.0-rc.2`, is superseded
by `0.6.0` and is not a rollback target.
The `0.7.0` release candidates, `0.7.0-rc.1` and `0.7.0-rc.2`, are superseded
by `0.7.0` and are not rollback targets.
The `0.8.0` release candidate, `0.8.0-rc.1`, is superseded by `0.8.0` and is
not a rollback target.
The `0.9.0` release candidates, `0.9.0-rc.1` and `0.9.0-rc.2`, are superseded
by `0.9.0` and are not rollback targets.
The `0.9.1` release candidate, `0.9.1-rc.1`, is superseded by `0.9.1` and is
not a rollback target.
The `0.9.2` release candidate, `0.9.2-rc.1`, is superseded by `0.9.2` and is
not a rollback target.
The `0.9.3` release candidate, `0.9.3-rc.1`, is superseded by `0.9.3` and is
not a rollback target.
The `0.9.4` release candidates, `0.9.4-rc.1` and `0.9.4-rc.2`, are superseded
by `0.9.4` and are not rollback targets; the web app of `0.9.4-rc.1` re-sends
a page that the live server closed as too large or nested too deeply, without
pause, and shows no limit banner.
The `0.9.5` release candidate, `0.9.5-rc.1`, is superseded by `0.9.5` and is
not a rollback target.
The `0.9.6` release candidates, `0.9.6-rc.1` and `0.9.6-rc.2`, are superseded
by `0.9.6` and are not rollback targets; `0.9.6-rc.1` does not have the
invitation, account, project publishing and page rules of `0.9.6`.
The `0.9.7` release candidate, `0.9.7-rc.1`, is superseded by `0.9.7` and is
not a rollback target.
The `0.9.8` release candidate, `0.9.8-rc.1`, is superseded by `0.9.8` and is
not a rollback target.
The `0.9.9` release candidate, `0.9.9-rc.1`, is superseded by `0.9.9` and is
not a rollback target.
The `0.9.10` release candidate, `0.9.10-rc.1`, is superseded by `0.9.10` and
is not a rollback target.
The `0.9.11` release candidate, `0.9.11-rc.1`, is superseded by `0.9.11` and
is not a rollback target.
The `0.9.12` release candidate, `0.9.12-rc.1`, is superseded by `0.9.12` and
is not a rollback target.
The `0.9.13` release candidate, `0.9.13-rc.1`, is superseded by `0.9.13` and
is not a rollback target.
The `0.9.14` release candidate, `0.9.14-rc.1`, is superseded by `0.9.14` and
is not a rollback target.
The `0.9.15` release candidate, `0.9.15-rc.1`, is superseded by `0.9.15` and
is not a rollback target.
The `0.9.16` release candidate, `0.9.16-rc.1`, is superseded by `0.9.16` and
is not a rollback target.
The `0.9.17` release candidates, `0.9.17-rc.1` and `0.9.17-rc.2`, are superseded by
`0.9.17` and are not rollback targets.
The `0.9.18` release candidates, `0.9.18-rc.1` and `0.9.18-rc.2`, are superseded by
`0.9.18` and are not rollback targets.
The `0.9.19` release candidate, `0.9.19-rc.1`, is superseded by `0.9.19` and
is not a rollback target.
The `0.9.20` release candidate, `0.9.20-rc.1`, is superseded by `0.9.20` and
is not a rollback target.
The release candidates `0.9.21-rc.1` and `0.9.23-rc.1` are superseded by `0.9.23` and
are not rollback targets.
`0.9.21` and `0.9.22` were consumed by incomplete publications: the registry refused their
`live` image, so only some of their images are in GHCR, and neither a chart nor a GitHub
Release was published for them. Do not deploy these images; the two versions are neither
upgrade nor rollback targets.
`0.9.20` is the previous stable release and the supported rollback target for this one;
rolling back to it needs no schema change, no worker stop, no queue drain and no change to
the values. Run `helm upgrade` with `--version 0.9.20`. The images and the version change.
An all-in-one installation that follows the `stable` tag has to name `v0.9.20` to roll
back, because `stable` now points to `0.9.23`.
Both releases have the same database. After the rollback, menus and calendars can close a work
item opened beside a list again, and a date chosen there is not saved, and the security fixes
in the `ws` library are missing; the
[release notes](../releases/hangar-v0.9.23.md#known-limitations-and-rollback) say more.
Rolling back further, to `0.9.19`, needs no schema change, no worker stop, no queue drain and
no change to the values. Run `helm upgrade` with `--version 0.9.19`. The images and the version change.
An all-in-one installation that follows the `stable` tag has to name `v0.9.19` to roll
back that far, because `stable` points to `0.9.23`.
Migration `db.0137`, which `0.9.20` adds, stays applied. It only adds a nullable column
and a partial unique index to `issue_sequences`; `0.9.19` leaves the column empty and runs on
the migrated database, so neither reverse the migration nor restore a backup for the rollback.
A failed upgrade that Helm rolls back on its own is covered by the same rule. After the
rollback, saving again after a lost answer creates a second work item again, and work items of
archived cycles and modules are missing again in lists grouped by them, and the edit dialog can
disappear again when a save moves its work item out of the list; the
[release notes](../releases/hangar-v0.9.20.md#known-limitations-and-rollback) say more.
A rollback to `0.9.18` or an older release is not tested on a database that `db.0137` has
migrated. What follows about these releases describes a rollback without that migration. From
`0.9.20` or `0.9.23`, try it on a copy of the database first, or restore the
[recovery point](operations.md#3-create-a-coordinated-recovery-point) made before `db.0137` ran.
Rolling back to `0.9.18` needs no schema change, no worker stop, no queue drain and
no change to the values. Run `helm upgrade` with `--version 0.9.18`. The images and the version change.
An all-in-one installation that follows the `stable` tag has to name `v0.9.18` to roll
back that far, because `stable` points to `0.9.23`.
That rollback itself changes no data in the database, and sign-in codes keep working. Work items
whose last label, assignee or module was removed are then missing again in lists grouped by
it; the
[release notes](../releases/hangar-v0.9.19.md#known-limitations-and-rollback) say more.
Rolling back to `0.9.17` needs no schema change, no worker stop, no queue drain and no change to
the values. Run `helm upgrade` with `--version 0.9.17`. The images and the version change.
An all-in-one installation that follows the `stable` tag has to name `v0.9.17` to roll
back that far, because `stable` points to `0.9.23`.
That rollback itself changes no data in the database. The API of `0.9.17` empties the cache at
every start, so sign-in codes requested before stop working. When somebody next saves the
schedule of a Workshop, `0.9.17` counts the due dates of its checklist tasks the old way
again and moves finished tasks too; the
[release notes](../releases/hangar-v0.9.18.md#known-limitations-and-rollback) say more.
Rolling back to `0.9.16` needs no schema change, no worker stop, no queue drain and no change to
the values. Run `helm upgrade` with `--version 0.9.16`. The images and the version change.
An all-in-one installation that follows the `stable` tag has to name `v0.9.16` to roll
back that far, because `stable` points to `0.9.23`.
That rollback changes no data in the database; it brings back email that is lost when the
mail server is unreachable, workers that do not log why a task failed, and pages that
download the editor before they need it. Email that waits for another attempt may not be
sent; see [Background tasks across an upgrade](#background-tasks-across-an-upgrade).
Rolling back further, to `0.9.15`, needs no schema change, no worker stop and no queue
drain. Run `helm upgrade` with `--version 0.9.15`. Its chart refuses
`mail.worker.concurrency`, so remove it from your values file first and do not use
`--reuse-values`, which carries it over; it ignores `worker.concurrency` and
`externalWorker`. The images and the version change, the `external-worker`
Deployment is removed, and the API ConfigMap loses `EXTERNAL_QUEUE_ENABLED`.
Webhooks, exports and other slow tasks that still wait run six hours after they
were queued; see [Background worker processes](#background-worker-processes). An
all-in-one installation that follows the `stable` tag has to name `v0.9.15` to roll
back that far, because `stable` points to `0.9.23`.
That rollback changes no data in the database; it brings back one worker process per CPU
core, and slow webhooks and exports that delay history, notifications and sign-in
codes.
Rolling back further, to `0.9.14`, needs no schema change, no worker stop and no queue
drain, because `0.9.15` adds no migration and adds and changes no
background task. Run `helm upgrade` with `--version 0.9.14`. Its chart refuses
`application.anonRateLimit` and `application.instanceRateLimit`, so remove them
from your values file first and do not use `--reuse-values`, which carries them
over. The images and the version change, and the API ConfigMap loses
`ANON_RATE_LIMIT` and `INSTANCE_RATE_LIMIT`. An all-in-one installation that
follows the `stable` tag has to name `v0.9.14` to roll back that far, because `stable`
points to `0.9.23`. That rollback changes no data; it brings back the lost mentions,
the repeated work items in filtered lists, the limit of 30 page loads a minute and
the earlier rules for project invitations, and links in project invitation emails
stop working.
Rolling back further, to `0.9.13`, needs no schema change, no worker stop, no queue
drain and no change to the values, because `0.9.14` adds no migration
and adds and changes no background task. Run `helm upgrade` with
`--version 0.9.13`. The images and the version change, and the chart no longer
passes `API_DATABASE_POOL_SIZE` to the API; it ignores an `api.databasePoolSize`
left in your values. An all-in-one installation that follows the `stable` tag
has to name `v0.9.13` to roll back that far, because `stable` points to `0.9.23`.
That rollback changes no data; it brings back a new database
connection for every API request, without a limit on how many are open, and the
earlier invitation rules.
Rolling back further, to `0.9.12`, needs no schema change, no worker stop, no queue
drain and no change to the values, because `0.9.13` adds no migration
and adds and changes no background task, and its chart's templates and schema
are those of `0.9.12`. Run `helm upgrade` with `--version 0.9.12`. The images
and the version change, and the chart drops `jit=off` from the default of
`evaluation-postgresql.args`, so the evaluation PostgreSQL restarts once with
JIT on. An all-in-one installation that follows the `stable` tag has to name
`v0.9.12` to roll back that far, because `stable` points to `0.9.23`. That
rollback changes no data; it brings back the slower lists, Gantt
charts and work item history of large projects, the uncompressed web and God
Mode files, and edits that make the rest of the workspace wait.
Rolling back further, to `0.9.11`, needs no schema change, no worker stop, no
queue drain and no change to the values, because `0.9.12` adds no migration and
adds and changes no background task, and its chart's templates, schema and
values are those of `0.9.11`. Run `helm upgrade` with `--version 0.9.11`. An
all-in-one installation that follows the `stable` tag has to name `v0.9.11` to
roll back that far, because `stable` points to `0.9.23`. That rollback changes
no data; it brings back dates in the browser's language on the capacity screens
and on Workshops, and the Workshop summary that cuts off its dates at 1440
pixels.
Rolling back further, to `0.9.10`, needs no schema change, no worker stop, no
queue drain and no change to the values, because `0.9.11` adds no migration
and adds and changes no background task, and its chart's templates, schema
and values are those of `0.9.10`. Run `helm upgrade` with `--version 0.9.10`;
only the images and the version change. An all-in-one installation that
follows the `stable` tag has to name `v0.9.10` to roll back that far, because
`stable` points to `0.9.23`. That rollback changes no data; it brings back the
earlier axios, domutils, sanitize-html and postcss-selector-parser, which the
advisories this release addresses do not affect either, and the `live` and
`space` images that the image scan flags for axios 1.20.0 and domutils 4.0.2.
Rolling back further, to `0.9.9`, needs no schema change, no worker stop, no
queue drain and no change to the values, because `ext.0041` gives the column that
`ext.0040_checklist_due_date_source` adds the database default `manual`, so
the `0.9.9` code, which leaves the column out of its inserts, keeps working
with both migrations applied; `0.9.10` adds and changes no background task;
and its chart's templates, schema and values are those of `0.9.9`. Run
`helm upgrade` with `--version 0.9.9`; only the images and the version
change. An all-in-one installation that follows the `stable` tag has to name
`v0.9.9` to roll back that far, because `stable` points to `0.9.23`. That
rollback changes no other data: Workshop schedule history entries
stay stored, and the `0.9.9` web app does not show them, and calendar
invitations that were withdrawn or sent again stay so. The rollback brings
back the `0.9.9` API: Workshops created or retyped in the app without an
active-trainer assignee, archived and deleted Workshops that keep taking
trainer time and keep their invitations, the Workshop schedule endpoint
without the guest rule, the default checklist on app creation only, no
Workshop schedule in the v1 API, and the calendar picker without marks after a
`SECRET_KEY` rotation. It also brings back the `0.9.9` web app, without
confirmations for removing sessions and deleting plans and with the planner in
UTC.
Rolling back further, to `0.9.8`, needs no schema change, no worker stop, no
queue drain and no change to the values, because `0.9.9` adds and changes no
background task and its chart's templates, schema and values are those of
`0.9.8`. Run `helm upgrade` with `--version 0.9.8`; only the images and the
version change. An all-in-one installation that follows the `stable` tag has
to name `v0.9.8` to roll back that far, because `stable` points to `0.9.23`.
That rollback changes no data: activity entries, notifications and
subscriptions recorded on `0.9.9` stay in place. The rollback brings
back the `0.9.8` API: activity and webhook values built from the request body,
no activity or notification for work items added to a module through the v1
API, server errors for the requests that `0.9.9` refuses with 400, and
export links signed for boto3's default region when
`externalServices.objectStorage.pathStyle` is `false`. It also brings back the
`0.9.8` web app, with the phone sidebar that starts open.
Rolling back further, to `0.9.7`, needs no schema change, no worker stop, no
queue drain and no change to the values either, because `0.9.8` adds and
changes no background task and its chart's templates, schema and values are
those of `0.9.7`. Run `helm upgrade` with `--version 0.9.7`; only the images
and the version change. An all-in-one installation that follows the `stable`
tag has to name `v0.9.7` to roll back that far, because `stable` points to
`0.9.23`. That rollback changes no data: providers switched on in God Mode
stay switched on, which `0.9.7` ignores for GitHub, GitLab and Gitea. The
rollback brings back the `0.9.7` API: GitHub, GitLab and Gitea sign-in through
a provider switched off in God Mode while its credentials are stored, points
estimate values that are not numbers, burndown and totals that fail on such a
value, and a server error for a v1 API intake item with an over-long name. It
also brings back the `0.9.7` web app, with the earlier phone layout and
expanded rows that close on a refresh.
Rolling back further, to `0.9.6`, needs no schema change, no worker stop, no
queue drain and no change to the values either, because `0.9.7` adds and
changes no background task, and the `0.9.6` chart accepts and ignores
`live.shutdownTimeoutSeconds`, the one value `0.9.7` adds. Run
`helm upgrade` with `--version 0.9.6`; the images and the version change, and
the Live ConfigMap loses `LIVE_SHUTDOWN_TIMEOUT_SECONDS`. An all-in-one
installation that follows the `stable` tag has to name `v0.9.6` to roll back
that far, because `stable` points to `0.9.23`. That rollback does not
undo what `0.9.7` did to data: sub-work items that a delete detached stay
without a parent. The rollback brings back the `0.9.6` API: the
restricted-guest rule only where `0.9.6` applied it, so analytics, epics,
reactions, notifications, the activity feed, the dashboard, recents, page
images, relations and search again show or count work items a restricted
guest or former member cannot view; the project write rules of `0.9.6` for
page parents, cycles, project members, estimates, work item deletes,
workspace views, labels and intake; the Spaces short link for anyone; older
assets authorized by uploader or workspace admin alone; published boards that
list every intake item; reactions stored as any text; and API activity rows
for refused keys. It also brings back the `0.9.6` live server and web app:
collaboration sockets without the authorization deadline, a stop that waits
for the deadline with an editor connected and exits with an error, editors
that give up reconnecting after about three seconds, and a page save refused
because the page is locked or archived that fails without notice.

The rollback also brings back the `0.9.6` authentication rules: God Mode
no longer requires the console mark on a session, sign-in applies project
invitations again, a malformed invitation list answers a server error,
`next_path` is checked only before decoding, and `create_instance_admin`
promotes an unverified account without a flag. God Mode sessions opened on
`0.9.7` keep working, because `0.9.6` ignores the console mark; console
sessions opened after the rollback carry no mark, so upgrading again signs
each administrator out of God Mode once more. New sign-in and email-change
codes have 6 digits again, and an 8-digit code sent before the rollback still
works until it expires.

Rolling back further, to `0.9.5`, needs no schema change, no worker stop, no
queue drain and no change to the values either, because `0.9.6` adds and
changes no background task and its chart's templates, schema and values are
those of `0.9.5`. Run `helm upgrade` with `--version 0.9.5`. An all-in-one
installation that follows the `stable` tag has to name `v0.9.5` to roll back
that far, because `stable` points to `0.9.23`. That rollback does not undo what
`0.9.6` did to accounts:
email addresses it marked as verified stay verified, which `0.9.5` ignores for
invitations; personal API tokens it deactivated stay inactive; passwords it
replaced stay replaced; and sessions it ended stay ended. Users still have to
reset their password or create new tokens, and a rollback does not restore an
integration that stopped at its owner's first proof. The rollback brings back
the `0.9.5` API: invitations listed, accepted and applied at sign-in without
proof of the email address, with the token and invite link in the invitations
list; password sign-ups with sign-up disabled admitted without the invitation
token; passwords, sessions and API tokens that survive the first proof of the
address; project publishing by any project member; page updates that store the
lock state and archive date; and page locking by any project member. It also
brings back the `0.9.5` web app: when the network comes back, the open screen
is replaced by a spinner and opened again, which after a limit close reconnects
the page, closes it again and hides the limit banner for about ten seconds; and
a user removed from a workspace keeps seeing it, with their project roles,
until the page is reloaded, while the API refuses their requests. It also
brings back postcss 8.5.25 and picomatch 2.3.2 for every user of picomatch,
which no advisory affects.
Rolling back further, to `0.9.4`, needs no schema change, no worker stop, no
queue drain and no change to the values either, because `0.9.5` adds and
changes no background task and its chart's templates, schema and values are
those of `0.9.4`. Run `helm upgrade` with `--version 0.9.4`. An all-in-one
installation that follows the `stable` tag has to name `v0.9.4` to roll back
that far, because `stable` points to `0.9.23`. That rollback brings back the
`0.9.4` page editor after a limit close: one automatic save attempt that the API
refuses before the limit banner shows, and a reconnect after such a close, when
the tab regains focus or the network comes back, that repeats the close and
another refused attempt, hiding the banner for about ten seconds each time; and
no notice that saving works again after Ctrl+S has saved the reduced page. It
also brings back the build-time Vite and semver releases of `0.9.4`, which do
not affect a running deployment. Rolling back further, to `0.9.3`, needs no
schema change, no worker stop and no queue drain either, because `0.9.4` adds
and changes no background task. An all-in-one installation that follows the
`stable` tag has to name `v0.9.3` to roll back that far, because `stable` points
to `0.9.23`. The images change, and the chart drops
`application.unboundImageSweep` and `application.issueExportRateLimit`. If your
values set `application.unboundImageSweep` or
`application.issueExportRateLimit`, remove them first, because the `0.9.3`
chart's schema refuses keys it does not know; then run `helm upgrade` with
`--version 0.9.3`. The API ConfigMap then loses both keys, the API, Live, worker
and scheduler Pods restart, and the sweep runs in `dry-run` with exports limited
to 10 an hour per user again, whatever you had set. The rollback also brings
back JSON request bodies, form and multipart JSON values, filters, import
configurations, provider responses, ID tokens and security-key responses decoded
without a nesting limit, so deeply nested JSON can again crash an API worker
process; JSON parse errors that quote the decoder's message; rate settings with
any count; page saves without a nesting limit; and the web app's fallback save
that re-sends a page the live server closed as too large, about once a second,
with no size limit banner, and that sends refused saves from the browser of a
user who cannot edit the page whenever the live connection drops.
Rolling back further, to `0.9.2`, needs no schema change either. Every chart
before `0.9.4-rc.1` refuses the two new values, so if your values set them,
remove them first for this and every older target. An all-in-one
installation that follows the `stable` tag has to name `v0.9.2` to roll back
that far, because `stable` points to `0.9.23`. The images change, and
the chart drops `evaluation-postgresql.args`, so the evaluation PostgreSQL
restarts with the PostgreSQL defaults for `log_min_error_statement` and
`log_error_verbosity`; the production profile's values need no change.
`0.9.3` adds one scheduled task, `delete_unbound_images`, which takes no
arguments; a `0.9.2` worker discards a queued message for it, which carries no
personal data, so the workers need not be stopped and the queue need not be
drained first. The `0.9.2` scheduler keeps sending `delete_unbound_images`
daily after the rollback, which is harmless; see
[Background tasks across an upgrade](#background-tasks-across-an-upgrade).
Besides what a rollback to `0.9.3` brings back, it brings back new export files written
`public-read` to path-style object storage, exports without their own rate
limit, database error messages and `DETAIL` lines with the row values they
quote in the API and worker logs and in the stored error texts of failed
project copies, exports and email notifications, sign-in and sign-out saves that write every
column of the user row, `sub_issues_count` that counts sub-work items of other
projects and those a restricted guest cannot list, malformed date filters that
get 500 or are ignored, the bookkeeping keys in `storage_metadata`, page
duplicates that can lose an edit made during the copy, the editor's broken
preview after a failed image upload, and no unbound-image sweep; images the
sweep deleted stay deleted.
Rolling back further, to `0.9.1`, needs no schema change either; as for
`0.9.2`, the images change and the chart drops `evaluation-postgresql.args`.
An all-in-one installation that follows the `stable` tag has to name `v0.9.1`
to roll back that far, because `stable` points to `0.9.23`. `0.9.2` adds no
background task, and a `0.9.1` worker discards `delete_unbound_images` like a
`0.9.2` one, so the queue need not be drained first. Rolling back to `0.9.1`
also brings back
other people's email addresses for a workspace guest's API key in expanded
users and intake `source_email`, and no own `email` for a guest on the v1
project member endpoints.
Rolling back further, to `0.9.0`, needs no schema change either; as for
`0.9.2`, the images change and the chart drops `evaluation-postgresql.args`.
An all-in-one installation that follows the `stable` tag has to name `v0.9.0`
to roll back that far, because `stable` points to `0.9.23`. Neither `0.9.1` nor
`0.9.2` adds a background task, and a `0.9.0` worker discards
`delete_unbound_images` like a `0.9.2` one, so the queue need not be drained
first. Rolling back to `0.9.0` also
brings back sub-work items that
restricted guests can list under any work item, any `group_by` on that list,
project search and the v1 project endpoints that count deactivated and removed
memberships, public projects listed to workspace guests in search and the v1
API, every project's estimates for every workspace member, the cached
estimates list, link previews and webhook deliveries that read whole responses
without a time limit, link-preview icons stored from any response, v1 work
item `state`, `parent` and `type` accepted and ignored, v1 creates checked
without the project's default type,
member email addresses for guests' API keys and in the workspace user
profile, removed members in the v1 project member list, provider tokens and
metadata in the connected-accounts API, the earlier editor asset key rules,
sign-in that fails without a `User-Agent` header or a provider's avatar or
name, and `ws` 8.21.0 and 7.5.11, `dompurify` 3.4.17, `compress` v1.20.1 in the
proxy's Caddy and Django 5.2.17 with the advisories the release notes list.
Rolling back further, to `0.8.0`, needs no schema change either; as for
`0.9.2`, the images change and the chart drops `evaluation-postgresql.args`.
An all-in-one installation that
follows the `stable` tag has to name `v0.8.0` to roll back that far, because
`stable` points to `0.9.23`. Before rolling back to `0.8.0`, stop the API (scale
it to 0) and let the current workers drain the queue: a `0.8.0` worker
discards a forgotten-password message and logs it whole, email included, and
fails a page copy that a `0.9.0` or later API queued. If such messages remain,
keep the `0.8.0` workers stopped until they are drained by a `0.9.0` or later
worker or purged, or roll forward instead, as
[Rolling back from a release that added a background task](operations.md#rolling-back-from-a-release-that-added-a-background-task)
describes. Rolling back to `0.8.0` also brings back sign-in limited per client address only,
forgotten-password requests whose work depends on the account, reset emails
and usable reset links for deactivated and bot accounts, a published board's
reset link that opens a 404 page, a web reset page that keeps the link in the
address bar and sends `strict-origin-when-cross-origin`, `web` and `admin`
access logs in nginx's combined format with query strings and Referer, a
`space` access log with query strings, an empty `CORS_ALLOWED_ORIGINS` that
allows every origin with credentials (the chart always sets it), unchecked
origin entries, recorded client addresses taken from the leftmost
`X-Forwarded-For` entry, IPv6 clients limited per address when
`application.numProxies` is set, the Content-Security-Policy report cap shared
by everyone behind the proxy, rate settings read unchecked, the upload limit on
the project asset endpoint only, page copies without a bound, required property
values written after the work item, the reset and current-password limits
removed, no forgot-password link on the boards' sign-in, no
`clear_signin_budget`, no reset notice on the web app's sign-in, web app
sign-in and workspace redirects that add a history entry, and `react-router`
8.3.0 and `cross-spawn` 7.0.6 with the advisories the release notes list.
Rolling back further, to `0.7.0`, needs no schema change or values change
either, and only the images change: every
`contentSecurityPolicy.spaceFrameAncestors` value that `0.8.0` accepts,
`0.7.0` accepts too. An all-in-one installation that follows the `stable` tag
has to name `v0.7.0` to roll back that far, because `stable` points to
`0.9.23`. Rolling back to `0.7.0` also brings back
the Spaces start page without `X-Content-Type-Options` and `Referrer-Policy`,
the board pages' older header set (`Referrer-Policy: origin-when-cross-origin`,
HSTS with `preload`, no `X-Frame-Options`), an embedding list that the `space`
pods put into the policy unchecked, a Spaces sign-in page that the embedding
sites may frame, Spaces static files without those two headers, copy buttons
that do nothing over plain http, the `api` request log with query strings and
password-reset tokens in the path, uvicorn and gunicorn access logs that are
configured again, API activity log rows that store the query string,
credential headers other than `X-Api-Key`, `Authorization` and `Cookie`, the
request body and the response body as they were, the 400 when an image is
pasted into the create work item or intake dialog, the bulk image endpoint
that moves images between work items and drafts, and the move of a workspace
draft to a project that always fails in the web app. Images pasted on `0.8.0`
or `0.8.0-rc.1` that are still pending (for example from a create dialog
closed without saving) become readable by every member of their project,
guests included, and can be deleted under `0.7.0`'s rules. The upload limit
does not apply there. Images bound on `0.8.0` or `0.8.0-rc.1` stay bound.
Rolling back further, to `0.6.0`, needs no schema change or values change
either, and only the images change. An all-in-one installation that follows
the `stable` tag has to name `v0.6.0` to roll back that far, because `stable`
points to `0.9.23`. Rolling back to `0.6.0` also brings back the editor's
toolbar, menus, popovers, tables, image controls, code block and callout colour
picker on the `v1.4` components, editor links with any scheme that parses, the
inline handler attributes written on link hover, the error on Escape in the
emoji suggestions, the 400 when a new comment takes a pasted image, the looser
rules for binding images to comments, the PDF export that takes its request's
workspace slug and ids
unchecked and prints emoji as broken characters, callout emoji as code points
and mentions as `@user_mention`, leaves out emoji typed in the editor and
makes every link in the PDF clickable whatever its scheme, the editor's
Markdown serializer that writes an unknown emoji name unchecked, the
unhandled rejection that every `live` pod logs when a page too large to save
is closed, and the `live` request log that records full request headers,
cookies included, and query strings. Links that lost their address on
`0.7.0`, `0.7.0-rc.1` or `0.7.0-rc.2` and were saved without it do not come
back.
Rolling back further, to `0.5.0`, needs no schema change or values change
either, and only the images change. An all-in-one installation that follows
the `stable` tag has to name `v0.5.0` to roll back that far, because `stable`
points to `0.9.23`. Rolling back to `0.5.0` also brings back the visual test
seed command that runs without an opt-in, the callout logo that the editor's
Markdown serializer writes unchecked, the active cycles upsell page, the old
callout logo picker, profile activity rows that do not say what a worklog entry
did, and the web app's profile, notifications, home page and Hangar's own
screens on the `v1.4` components. Rolling back further, to `0.4.0`, needs no
schema change or values change either, and only the images change; it also
brings back worklog entries, with the
logged time, in the profile activity feed and its export, the public API's
activity list and detail, and the notifications of project guests; the intake
endpoint that answers 500 and leaves a stray work item on a project without
intake, and the public API that accepts intake writes while intake is turned
off; the "Upgrade" button on the active cycles page that links off the instance regardless of the external
links switch, "No estimate" that does not clear an estimate, the create dialog
without a work item type's custom properties, and the web app's work items,
cycles, modules, views, pages and intake on the `v1.4` components. Rolling back
further, to `0.3.0`, needs no schema change or values change either, and only
the images change. License migration `0025` only adds a
configuration row that `0.3.0` does not read, so it stays in place. Rolling
back that far also brings back the previous design of the published boards, a public board
API that names every project member and assignee, the web app on the `v1.4`
design tokens and components, workspace members who can invite people and
change or withdraw any pending invitation, and a worker log that prints every
task's arguments, password-reset tokens and sign-in codes included. It also
stops recording page versions; those already recorded stay readable. Rolling back further, to `0.2.2`, needs no schema change or values
change either, but brings back the previous God Mode design. Rolling back
further, to `0.2.1`, needs no schema change or values
change either, but brings back the God Mode sessions that survive clone
detection. Rolling back further, to `0.2.0`, needs no
schema change or values change either. Rolling back further, to `0.1.4`, needs no
schema change either, and pages edited on `0.2.0` or later stay readable
there because the stored Yjs documents do not change. It brings back the
`0.1.4` collaboration bug, in which concurrent edits to one page are lost, so
roll back that far only when you need to. Rolling back further, to `0.1.3`, needs no schema change either, but
`application.numProxies` must be removed from the values first because the
`0.1.3` schema rejects it. Rolling back to `0.1.2` needs no schema change either (the `db.0136` index can
stay), and neither does rolling back further, to `0.1.1`, `0.1.0`, `rc.72`, `rc.71`, `rc.70` or `rc.69`. Rolling back to `rc.68` needs migration
`db.0135` reversed first, as described below. Rolling
back to `rc.67` after that needs no other schema change.
Rolling back to `rc.66` needs none either and restores the larger `space` and
`live` images. Rolling
back to `rc.65` also needs no schema change and restores the
looser asset rules and the previous Caddy build of the proxy. `rc.62`
is **not a usable target for any deployment with Google Calendar capacity
enabled**: every call to Google fails on it, so roll back past it, to `rc.61`.
Earlier `rc.12` through `rc.17` additionally contain frontend migration failures.
Rolling back further, to rc.64, is safe for the database: reversing migration `0134` is
allowed and does nothing, so the deploy boards it repaired stay repaired, which the older build reads
without trouble. The evaluation object store returns to SeaweedFS 4.39, which
reads what 4.48 wrote, and again leaves its filer and volume ports unsigned behind
NetworkPolicy alone. Rolling back to rc.63 additionally re-adds the Workshop type
to every project the next time system types are provisioned, drops the Workshop
role properties and everything recorded in them, and returns trainers whose hours
rc.64 moved to the previous default. Going back further, to rc.61, additionally
returns the frontends to a report-only Content-Security-Policy, removes the
calendar write-back surfaces, and restores the previous training recognition --
which on a calendar that hides its guest list recognizes almost nothing. A
workshop already written to the shared calendar stays there; the older build
stops maintaining it rather than removing it. The license key dropped by rc.62
is not restored by a downgrade. Preserve a
database backup before upgrading and review the rollback limits in the release notes.
Published versions are immutable and are never repaired in place. In
particular, `rc.24`, `rc.25`, and `rc.28` each published only a subset of their
container sets and published no chart or GitHub Release.

## Documentation

- [Release `v0.9.23` notes](../releases/hangar-v0.9.23.md) — review
  security changes, migrations, compatibility, limitations, and rollback.
- [Install the evaluation profile](evaluation-install.md) — complete a first
  installation in a dedicated namespace.
- [Prepare the production profile](production-install.md) — configure external
  services and review the unsupported production path.
- [Configuration reference](configuration.md) — understand values, Secrets,
  routes, workloads, storage, and networking.
- [Operations](operations.md) — verify, upgrade, rotate credentials, back up,
  restore, roll back, and uninstall. Upgrades from `rc.51` onward follow
  [one procedure](operations.md#upgrade-from-rc51-or-later), with the
  release-specific steps in each release's notes.
- [Security and artifact verification](security.md) — understand the security
  model and [verify a release](security.md#verify-a-release): checksums,
  attestations, signatures, and anonymous access.
- [Troubleshooting](troubleshooting.md) — diagnose common installation and
  runtime failures without collecting credentials.
- [Chart source](../../charts/hangar/README.md) — chart-maintainer entry point.
  It names the same current release, retired versions, and rollback target as
  [Release identity](#release-identity).
- [Delivery and qualification plan](../kubernetes-deployment-plan.md) — normative
  requirements and remaining release gates.

Google Calendar trainer capacity is disabled by default. Enable
`googleCalendarCapacity.enabled` only after registering the Calendar OAuth
callback and adding `CALENDAR_TOKEN_ENCRYPTION_KEYS` to the application Secret.
Capacity lookups are bounded to 25 trainers and 14 days. Atomic Valkey-backed
admission is configured through `googleCalendarCapacity.limits.userRate` and
`googleCalendarCapacity.limits.workspaceRate`; defaults are `20/minute` and
`60/minute`, and admission fails closed while Valkey is unavailable. The web
client coalesces capacity refreshes and honours the endpoint's `Retry-After`
response when either limit is reached.
The previous release is `0.9.23-rc.1`, tag `hangar-v0.9.23-rc.1`, and chart
`ghcr.io/szymczag/charts/hangar:0.9.23-rc.1`, the release candidate for
`0.9.23`, which `0.9.23` supersedes and which is not a rollback target. The candidate
`0.9.21-rc.1` is superseded too. `0.9.21` and `0.9.22` were tagged but never published, and
there are no charts `0.9.21` and `0.9.22`. The
previous stable release and the rollback target is `0.9.20`, tag `hangar-v0.9.20`, and
chart `ghcr.io/szymczag/charts/hangar:0.9.20`. The stable release before it is `0.9.19`, tag
`hangar-v0.9.19`, and chart `ghcr.io/szymczag/charts/hangar:0.9.19`. The
`0.9.20` release candidate, `0.9.20-rc.1`, is superseded by `0.9.20` and is
not a rollback target. Anybody
still on rc.62 with calendar capacity enabled should leave it immediately:
every Google request fails on that release.

Charts `0.2.0-rc.1`, `0.2.0-rc.2` and `0.2.0-rc.3` were release candidates for
`0.2.0` and are superseded by it; do not install them. `0.2.0-rc.1` and its
images exist in the registry, but that candidate has no GitHub Release because a
workflow bug skipped the release job. `0.2.0` is built from the `0.2.0-rc.3`
source, so an installation on any of the candidates upgrades to `0.9.10` with
`helm upgrade` and `--version 0.9.10`, after stopping the workers as the 0.9.0
paragraph below describes; read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6, 0.9.5,
0.9.4, 0.9.3, 0.9.2, 0.9.1, 0.9.0, 0.8.0, 0.7.0, 0.6.0, 0.5.0 and 0.4.0 notes
below first.

Charts `0.3.0-rc.1` and `0.3.0-rc.2` were release candidates for `0.3.0` and are
superseded by it; do not install them. `0.3.0` is built from the `0.3.0-rc.2`
source, so an installation on either candidate upgrades to `0.9.10` with
`helm upgrade` and `--version 0.9.10`, after stopping the workers as the 0.9.0
paragraph below describes; read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6, 0.9.5,
0.9.4, 0.9.3, 0.9.2, 0.9.1, 0.9.0, 0.8.0, 0.7.0, 0.6.0, 0.5.0 and 0.4.0 notes
below first.

Charts `0.4.0-rc.1`, `0.4.0-rc.2`, `0.4.0-rc.3` and `0.4.0-rc.4` were release
candidates for `0.4.0` and are superseded by it; do not install them, and
upgrade an installation on any of them to `0.9.10` with `helm upgrade` and
`--version 0.9.10`. First stop the workers as the 0.9.0 paragraph below
describes. The upgrade needs no change to the values unless
`contentSecurityPolicy.spaceFrameAncestors` fails the check the 0.8.0-rc.1
paragraph below describes. `0.4.0` is built from the `0.4.0-rc.4` source, so
from `0.4.0-rc.4` the upgrade brings only what the 0.9.6, 0.9.6-rc.2,
0.9.6-rc.1, 0.9.5, 0.9.5-rc.1, 0.9.4, 0.9.4-rc.2, 0.9.4-rc.1, 0.9.3, 0.9.3-rc.1,
0.9.2, 0.9.2-rc.1, 0.9.1, 0.9.1-rc.1, 0.9.0, 0.9.0-rc.2, 0.9.0-rc.1, 0.8.0,
0.8.0-rc.1, 0.7.0, 0.6.0 and 0.5.0 paragraphs below describe. From `0.4.0-rc.1`
or `0.4.0-rc.2`, read the 0.4.0-rc.3 invitation note below before you run it;
from `0.4.0-rc.3`, the invitation switch keeps its value.

Chart `0.5.0-rc.1` was the release candidate for `0.5.0` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`, after stopping the workers as the 0.9.0
paragraph below describes. The upgrade runs only the `ext.0040` and `ext.0041`
migrations and needs no change to the values unless
`contentSecurityPolicy.spaceFrameAncestors` fails the check the 0.8.0-rc.1
paragraph below describes; only the images change. `0.5.0` is built from the
`0.5.0-rc.1` source plus the worklog and intake fixes of the 0.5.0 paragraph
below and the in-app release notes; read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6,
0.9.5, 0.9.4, 0.9.3, 0.9.2, 0.9.1, 0.9.0, 0.8.0, 0.7.0, 0.6.0 and 0.5.0
paragraphs below first.

Chart `0.6.0-rc.2` was the release candidate for `0.6.0` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`, after stopping the workers as the 0.9.0
paragraph below describes. The upgrade runs only the `ext.0040` and `ext.0041`
migrations and needs no change to the values unless
`contentSecurityPolicy.spaceFrameAncestors` fails the check the 0.8.0-rc.1
paragraph below describes; only the images change. `0.6.0` is built from the
`0.6.0-rc.2` source plus the in-app release notes; no application code changes.
There is no chart `0.6.0-rc.1`. Read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6,
0.9.5, 0.9.4, 0.9.3, 0.9.2, 0.9.1, 0.9.0, 0.8.0 and 0.7.0 paragraphs below
first.

Charts `0.7.0-rc.1` and `0.7.0-rc.2` were the release candidates for `0.7.0` and
are superseded by it; do not install them, and upgrade an installation on either
of them to `0.9.10` with `helm upgrade` and `--version 0.9.10`, after stopping
the workers as the 0.9.0 paragraph below describes. The upgrade runs only the
`ext.0040` and `ext.0041` migrations and needs no change to the values unless
`contentSecurityPolicy.spaceFrameAncestors` fails the check the 0.8.0-rc.1
paragraph below describes; only the images change. Read the 0.9.10, 0.9.9,
0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4, 0.9.3, 0.9.2, 0.9.1, 0.9.0 and 0.8.0
paragraphs below first. `0.7.0` is built from the `0.7.0-rc.2` source plus the
editor focus fix the 0.7.0 paragraph below describes and the in-app release
notes. From `0.7.0-rc.1`, read the live log note in the 0.7.0-rc.2 paragraph
below before or right after you run it.

Chart `0.8.0-rc.1` was the release candidate for `0.8.0` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`, after stopping the workers as the 0.9.0
paragraph below describes. The upgrade needs no change to the values and runs
only the `ext.0040` and `ext.0041` migrations; only the images change. `0.8.0`
is built from the `0.8.0-rc.1` source plus the Compose and Swarm embedding
setting and the draft move fix the 0.8.0 paragraph below describes and the
in-app release notes. Read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4,
0.9.3, 0.9.2, 0.9.1, 0.9.0 and 0.8.0 paragraphs below first.

Charts `0.9.0-rc.1` and `0.9.0-rc.2` were the release candidates for `0.9.0` and
are superseded by it; do not install them, and upgrade an installation on either
of them to `0.9.10` with `helm upgrade` and `--version 0.9.10`. The upgrade
needs no change to the values and runs only the `ext.0040` and `ext.0041`
migrations, and the workers need not be stopped first: the candidates' workers
already run `send_password_reset_email`. Only the images change. `0.9.0` is
built from the `0.9.0-rc.2` source plus the in-app release notes; no application
code changes. Read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4, 0.9.3,
0.9.2 and 0.9.1 paragraphs below first.

Chart `0.9.1-rc.1` was the release candidate for `0.9.1` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images change. `0.9.1` is built from the `0.9.1-rc.1` source plus
the sign-in fix the 0.9.1 paragraph below describes and the in-app release
notes. Read the 0.9.10, 0.9.9, 0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4, 0.9.3 and
0.9.2 paragraphs below first.

Chart `0.9.2-rc.1` was the release candidate for `0.9.2` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images change. `0.9.2` is built from the `0.9.2-rc.1` source plus
the in-app release notes; no application code changes. Read the 0.9.10, 0.9.9,
0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4 and 0.9.3 paragraphs below first.

Chart `0.9.3-rc.1` was the release candidate for `0.9.3` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images change. `0.9.3` is built from the `0.9.3-rc.1` source plus
the in-app release notes; no application code changes. Read the 0.9.10, 0.9.9,
0.9.8, 0.9.7, 0.9.6, 0.9.5, 0.9.4 and 0.9.3 paragraphs below first.

Charts `0.9.4-rc.1` and `0.9.4-rc.2` were the release candidates for `0.9.4` and
are superseded by it; do not install them, and upgrade an installation on either
of them to `0.9.10` with `helm upgrade` and `--version 0.9.10`. The upgrade
needs no change to the values, runs only the `ext.0040` and `ext.0041`
migrations and needs no worker stop; only the images and the version change.
`0.9.4` is built from the `0.9.4-rc.2` source plus the in-app release notes; no
application code changes. From `0.9.4-rc.1`, the upgrade also brings the `web`
save loop fix the 0.9.4-rc.2 paragraph below describes. Read the 0.9.10, 0.9.9,
0.9.8, 0.9.7, 0.9.6 and 0.9.5 paragraphs below first.

Chart `0.9.5-rc.1` was the release candidate for `0.9.5` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images and the version change. `0.9.5` is built from the
`0.9.5-rc.1` source plus the in-app release notes; no application code changes.
Read the 0.9.10, 0.9.9, 0.9.8, 0.9.7 and 0.9.6 paragraphs below first.

Charts `0.9.6-rc.1` and `0.9.6-rc.2` were the release candidates for `0.9.6` and
are superseded by it; do not install them, and upgrade an installation on either
of them to `0.9.10` with `helm upgrade` and `--version 0.9.10`. The upgrade
needs no change to the values, runs only the `ext.0040` and `ext.0041`
migrations and needs no worker stop; only the images and the version change.
`0.9.6` is built from the `0.9.6-rc.2` source plus the in-app release notes; no
application code changes. From `0.9.6-rc.1`, the upgrade also brings the `api`
and `web` changes the 0.9.6-rc.2 paragraph below describes; read the upgrade
notes in the [release notes](../releases/hangar-v0.9.6.md) first. Read the
0.9.10, 0.9.9, 0.9.8 and 0.9.7 paragraphs below first as well.

Chart `0.9.7-rc.1` was the release candidate for `0.9.7` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images and the version change. `0.9.7` is built from the
`0.9.7-rc.1` source plus the in-app release notes. Read the 0.9.10, 0.9.9 and
0.9.8 paragraphs below first.

Chart `0.9.8-rc.1` was the release candidate for `0.9.8` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images and the version change. `0.9.8` is built from the
`0.9.8-rc.1` source plus the in-app release notes. Read the 0.9.10 and 0.9.9
paragraphs below first.

Chart `0.9.9-rc.1` was the release candidate for `0.9.9` and is superseded by
it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs only the `ext.0040` and `ext.0041` migrations and needs no worker
stop; only the images and the version change. `0.9.9` is built from the
`0.9.9-rc.1` source plus the in-app release notes.

Chart `0.9.10-rc.1` was the release candidate for `0.9.10` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.10` with
`helm upgrade` and `--version 0.9.10`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.10` is built from the `0.9.10-rc.1` source plus the
checklist row lock fix the 0.9.10 paragraph below describes and the in-app
release notes.

Chart `0.9.13-rc.1` was the release candidate for `0.9.13` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.13` with
`helm upgrade` and `--version 0.9.13`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.13` is built from the `0.9.13-rc.1` source plus the
release notes and the in-app release notes.

Chart `0.9.14-rc.1` was the release candidate for `0.9.14` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.14` with
`helm upgrade` and `--version 0.9.14`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.14` is built from the `0.9.14-rc.1` source plus the
release notes and the in-app release notes.

Chart `0.9.15-rc.1` was the release candidate for `0.9.15` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.15` with
`helm upgrade` and `--version 0.9.15`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.15` is built from the `0.9.15-rc.1` source plus the
release notes and the in-app release notes.

Chart `0.9.16-rc.1` was the release candidate for `0.9.16` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.16` with
`helm upgrade` and `--version 0.9.16`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.16` is built from the `0.9.16-rc.1` source plus the
release notes, the in-app release notes and corrected guides.

Charts `0.9.17-rc.1` and `0.9.17-rc.2` were release candidates for `0.9.17` and are
superseded by it; do not install them, and upgrade an installation on either to `0.9.17`
with `helm upgrade` and `--version 0.9.17`. The upgrade needs no change to the values, runs
no migration and needs no worker stop; only the images and the version change. `0.9.17` is
built from the `0.9.17-rc.2` source plus the release notes, the in-app release notes and
corrected guides.

Charts `0.9.18-rc.1` and `0.9.18-rc.2` were release candidates for `0.9.18` and are
superseded by it; do not install them, and upgrade an installation on either to `0.9.18`
with `helm upgrade` and `--version 0.9.18`. The upgrade needs no change to the values, runs
no migration and needs no worker stop; only the images and the version change. `0.9.18` is
built from the `0.9.18-rc.2` source plus the release notes, the in-app release notes and
corrected guides.

Chart `0.9.19-rc.1` was the release candidate for `0.9.19` and is superseded by it; do not
install it, and upgrade an installation on it to `0.9.19` with `helm upgrade` and `--version
0.9.19`. The upgrade needs no change to the values, runs no migration and needs no worker
stop; only the images and the version change. `0.9.19` is built from the `0.9.19-rc.1` source
plus the release notes, the in-app release notes and corrected guides.

Chart `0.9.20-rc.1` was the release candidate for `0.9.20` and is superseded by it; do not
install it, and upgrade an installation on it to `0.9.20` with `helm upgrade` and `--version
0.9.20`. The upgrade needs no change to the values, runs no further migration and needs no
worker stop; only the images and the version change. `0.9.20` is built from the `0.9.20-rc.1`
source plus the release notes, the in-app release notes and corrected guides.

Charts `0.9.21-rc.1` and `0.9.23-rc.1` were release candidates and are superseded by `0.9.23`;
do not install them. There are no charts `0.9.21` and `0.9.22`, because these versions were
never published. Upgrade an installation on either candidate to `0.9.23` with `helm upgrade`
and `--version 0.9.23`. The upgrade needs no change to the values, runs no migration and needs
no worker stop; only the images and the version change. `0.9.23` is built from the
`0.9.23-rc.1` source plus the release notes, the in-app release notes and corrected guides.

Release 0.9.23 adds no migration and no background task compared with 0.9.20, and the API does
not change. Its values, Secrets and templates are those of 0.9.20. A press in the menus and
calendars of a work item opened beside a list no longer closes it, so dates chosen there are
saved. Escape keeps the work item dialog open, and on phones messages appear at the top of the
screen. The Live and Space images carry `ws` 8.23.4 and Live also `ws` 7.5.16, which fix four
vulnerabilities. Upgrade from 0.9.20 with `helm upgrade` and `--version 0.9.23` without
stopping the workers and without changing the values. This upgrade and the rollback were tested
on Compose, not yet on Kubernetes. Every image digest changes because every release rebuilds
all its images; of the application code, `web`, `admin` and `space` change, and `live` and
`space` get the newer `ws`. The [release notes](../releases/hangar-v0.9.23.md) list every
change. From a release older than 0.9.20, migration `db.0137` runs during this upgrade: read
the paragraphs below first. Rolling back to 0.9.20 needs no schema change; [Release
identity](#release-identity) describes it.

Release 0.9.20 adds one migration compared with 0.9.19,
`db.0137_issue_sequence_create_key`, and no `ext` or license migration. It adds a nullable
column, `create_key`, and a partial unique index to the table `issue_sequences`, in one
transaction, and changes no existing row. The migration Job of the new Helm revision runs it
while the Pods of 0.9.19 still serve requests; the new API and worker Pods wait until it is
done. In a test with about 1 million rows and constant traffic, the longest wait of a request
was 184 ms. A transaction that stays open on this table, such as that of a running `pg_dump`,
holds the migration up, and creating work items then waits as well. Each waiting request holds
a database connection, and an API process has 20 of them by default (`api.databasePoolSize`).
Because the Pods of 0.9.19 keep serving, a long wait uses them up, and other pages fail too,
until the transaction ends. This was tested with a lock on the same table, not with the
migration itself. So take the
[recovery point](operations.md#3-create-a-coordinated-recovery-point) first and let it finish
before `helm upgrade`. If the Job reaches its deadline, `migrator.activeDeadlineSeconds`, the
transaction leaves nothing behind, and the upgrade can be run again once the table is free.
Release 0.9.20 adds no background task, and its values, Secrets and templates are those of
0.9.19. A repeated **Save** after a lost answer creates no second work item, and work items of
archived cycles and modules have a column of their own. The edit dialog stays open when its work
item leaves the list. Upgrade from 0.9.19
with `helm upgrade` and `--version 0.9.20` without stopping the workers and without
changing the values. The upgrade with its migration and the rollback were tested on Compose,
not yet on Kubernetes. Every image digest changes because
every release rebuilds all its images; of the application code, `api` and `web` change. The
[release notes](../releases/hangar-v0.9.20.md) list every change. From a release older
than 0.9.19, read the paragraphs below first. Rolling back to 0.9.19 leaves the migration
applied; [Release identity](#release-identity) describes it.

Release 0.9.19 adds no migration and no background task compared with 0.9.18. Its values,
Secrets and templates are those of 0.9.18. Work items whose last label, assignee or module was
removed appear under "None" in lists grouped by it, instead of being left out. The total of a
grouped list counts each work item once, and project and published boards load faster. When
only a part of a new work item could be saved, the message that names the missing part stays
in front. Upgrade from 0.9.18 with `helm upgrade` and `--version 0.9.19` without stopping the
workers and without changing the values. This upgrade and the rollback were tested on Compose,
not yet on Kubernetes. Every image digest changes because every release rebuilds all its
images; of the application code, `api` and `web` change. The [release
notes](../releases/hangar-v0.9.19.md) list every change. From a release older than 0.9.18, read
the paragraphs below first. Rolling back to 0.9.18 needs no schema change; [Release
identity](#release-identity) describes it.

Release 0.9.18 adds no migration compared with 0.9.17. Its values, Secrets and templates
are those of 0.9.17. It adds one background task, which tells people about their Workshop
checklist tasks; [Background tasks across an upgrade](#background-tasks-across-an-upgrade)
says what that means while old workers still run. A work item can be copied together with
its sub-work items; the limit for this, `ISSUE_COPY_RATE_LIMIT`, is the default of
`30/hour` for each person. It cannot be changed through the chart in this release. Whoever
creates a Workshop chooses its checklist, and the due dates of checklist tasks are counted
in a new way. When only a part of a work item could be saved, saving again repeats only
that part and creates no second work item. After the upgrade, check the days in your
Workshop checklists. A start of the API Pod removes only cached responses, so sign-in codes
keep working and request limits go on; for the sign-in limits of one account, use
[`clear_signin_budget`](../sign-in-rate-limits.md). While the old and the new API Pod run
side by side, do not change settings in God Mode: the new one can show the old value for up
to two hours. Upgrade from 0.9.17 with `helm upgrade` and `--version 0.9.18` without
changing the values. Every image digest changes because every release rebuilds all its
images; of the application code, `api` and `web` change. The [release
notes](../releases/hangar-v0.9.18.md) list every change. From a release older than 0.9.17,
read the paragraphs below first. Rolling back to 0.9.17 needs no schema change; [Release
identity](#release-identity) describes it.

Release 0.9.17 adds no migration and no background task compared with 0.9.16. Its values,
Secrets and templates are those of 0.9.16. Email is tried again when the mail server is
unreachable: sign-in codes and password resets for about 8 minutes, invitations and account
notices for about three hours. With `mail.enabled`, work item notifications that are not
encrypted are tried again too, each attempt makes one request to the SES API, and the test
email in God Mode answers with an error when the mail server cannot be reached, but still
reports success when the server refuses the email for good. The workers log why a task
failed or why they stopped, and `worker` names a queue that RabbitMQ refuses; check alerts
that count error lines. Pages load the editor and the charts only when they need them.
Upgrade from 0.9.16 with `helm upgrade` and `--version 0.9.17` without stopping the workers
and without changing the values. Sign-in codes and codes for a changed address requested
before the upgrade, or before any other restart of the API Pod, stop working, also those
already delivered, because the API empties the cache when it starts
([#723](https://github.com/szymczag/hangar/issues/723)); request a new code. From
0.9.18, a start of the API Pod removes only cached responses, and codes keep working
until they expire, as long as Valkey keeps its data; a rollback to 0.9.17 or older still
ends them. Ask
people to send unfinished comments before the upgrade and to reload open tabs after it, because an open tab still runs the old code. Every image
digest changes because every release rebuilds all its images; of the application code,
`api`, `web` and `space` change. The [release notes](../releases/hangar-v0.9.17.md) list
every change. From a release older than 0.9.16, including 0.9.16-rc.1, read the 0.9.16
paragraph below first. Rolling back to 0.9.16 needs no schema change;
[Release identity](#release-identity) describes it.

Release 0.9.16 adds no migration and no background task compared with
0.9.15, and its Secrets are those of 0.9.15. It adds one Deployment,
`external-worker`, which requests 100m CPU and 512Mi of memory and runs webhooks,
exports, project copies and other slow tasks, so that history, notifications and
sign-in codes do not wait for them. Webhooks themselves can arrive later than before,
also on nodes with 4 cores. The new values are the section `externalWorker`,
with `enabled` (default `true`), and `worker.concurrency` and
`mail.worker.concurrency`; `worker` and `mail-worker` no longer start one process per
CPU core. The chart's NetworkPolicy covers the new Pods, and
`externalWorker.pdb.enabled` adds a PodDisruptionBudget. Before the upgrade:

- add `external-worker` to network, egress or firewall rules of your own that name
  `app.kubernetes.io/component: worker`;
- on the evaluation profile, set `api.databasePoolSize` to `10`, as the example values
  now do, so that the API and all workers fit the bundled PostgreSQL;
- with a RabbitMQ of your own, check that its user may configure, write and read the
  queues and exchanges `external` and `bulk`, and write to the default exchange
  (`amq.default`), as [the production guide](production-install.md#2-provision-external-services)
  describes.

Upgrade from 0.9.15 with `helm upgrade` and `--version 0.9.16` without stopping
the workers. `--reuse-values`
leaves the new worker out, `--reset-then-reuse-values` includes it. See
[Background worker processes](#background-worker-processes). Every image digest
changes because every release rebuilds all its images; of the application code, only
`api` changes. The [release notes](../releases/hangar-v0.9.16.md) list every
change. From a release older than 0.9.15, including 0.9.15-rc.1, read the 0.9.15
paragraph below first. Rolling back to 0.9.15 needs no schema change and no queue
drain, but `mail.worker.concurrency` has to be removed first;
[Release identity](#release-identity) describes it.

Release 0.9.15 adds no migration and no background task compared with
0.9.14, and its Secrets are those of 0.9.14. Two values are new:
`application.anonRateLimit` (default `30/minute`) and
`application.instanceRateLimit` (default `300/minute`), which the API ConfigMap
gets as `ANON_RATE_LIMIT` and `INSTANCE_RATE_LIMIT`; see
[Client IP and rate limiting](#client-ip-and-rate-limiting). Upgrade from 0.9.14
with `helm upgrade` and `--version 0.9.15` without stopping the workers and
without changing the values.
Page loads now have their own limit, and over it the web app says that there were
too many requests and opens by itself. Work items that match several values of one
filter are listed and counted once, so totals can be lower than before. Mentions
in new work items, and mentions added while somebody keeps editing a description,
now send notifications and emails; this includes work items that scripts create
through the public API with an HTML description. The link in a project invitation
email opens a page where the invited person joins the project; project invitations
sent before the upgrade have to be sent again, and new rules say who may invite
whom, see [project invitations](../authorization-model.md#project-invitations).
Edits of work items with long descriptions send far less data through the message
broker. Every image digest changes because every release rebuilds all its images.
The `api` and `web` code changes, and `admin` refuses one more reserved workspace
address, `project-invitations`. `web`, `admin`, `space` and `live` are built with a
newer axios, and the `proxy` code is unchanged. The
[release notes](../releases/hangar-v0.9.15.md) list every change. From a
release older than 0.9.14, including 0.9.14-rc.1, read the 0.9.14 paragraph below
first. Rolling back to 0.9.14 needs no schema change and no queue drain, but the
two new values have to be removed first;
[Release identity](#release-identity) describes it.

Release 0.9.14 adds no migration and no background task compared with
0.9.13, and its Secrets are those of 0.9.13. One value is new:
`api.databasePoolSize` (default `20`), which the chart passes to the API as
`API_DATABASE_POOL_SIZE`. Upgrade from 0.9.13 with `helm upgrade` and
`--version 0.9.14` without stopping the workers and without changing the
values. Before the upgrade,
check that your PostgreSQL allows the API 80 connections while the old and the
new Pod run side by side, and 40 afterwards; `0` turns the pool off. During the
upgrade from 0.9.13 itself, the old Pod still opens a connection for every
request, without a limit, so upgrade at a quiet time. On the evaluation profile, set the value to `10` on nodes with more than 16 CPU cores.
See [API database connections](#api-database-connections). While the database is
away, an API request now waits, usually 10 s and at most about 25 s, before it
fails; it used to fail at once. An AI request waits 2 minutes for an answer
instead of 10. A storage call during a request waits 30 s for an answer, so the
object storage must finish copying the largest allowed file in that time. Both
limits apply with the pool off, too. gunicorn's messages in the API log are JSON
lines now. Workspace invitations can be resent. Every image digest changes
because every release rebuilds all its images; the `admin`, `space`, `live` and
`proxy` code is unchanged. The [release notes](../releases/hangar-v0.9.14.md)
list every change. From a release older than 0.9.13, including 0.9.13-rc.1, read
the 0.9.13 paragraph below first. Rolling back to 0.9.13 needs no schema change,
no queue drain and no change to the values;
[Release identity](#release-identity) describes it.

Release 0.9.13 adds no migration and no background task compared with 0.9.12.
Its chart's templates, schema and Secrets are those of 0.9.12, and the
ConfigMaps stay the same. One default value changes:
`evaluation-postgresql.args` gains `-c jit=off`, so the evaluation PostgreSQL
Pod restarts once, and the API has no database until it is ready. Upgrade from
0.9.12 with `helm upgrade` and `--version 0.9.13` without stopping the workers.
Change the values only if they set `evaluation-postgresql.args`: add `-c` and
`jit=off` there, because Helm replaces the whole list. With an external
database, run `ALTER ROLE <role> SET jit = off;` as [PostgreSQL JIT
compilation](#postgresql-jit-compilation) describes. Every image digest changes
because every release rebuilds all its images. The `api` image reads one page of
work items instead of the whole project, sends work item history without the
description and no longer locks the workspace for an edit. The `web` and `admin`
images send their build files compressed and let browsers keep them; a proxy or
CDN in front of the cluster must pass `Content-Encoding`, `Vary` and
`Cache-Control` on unchanged. The `space`, `live` and `proxy` code is unchanged.
While the message broker is unreachable, an edit is stored although the client
gets a 500, and its history entry, description version, notifications and
webhooks are lost. During the rolling update, old and new API processes can
still deadlock under heavy load, so an occasional edit may fail and has to be
repeated, about as often as on 0.9.12, until the last old Pod stops. The
[release notes](../releases/hangar-v0.9.13.md) list every change. From a release
older than 0.9.12, including 0.9.12-rc.1, read the 0.9.12 paragraph below first.
Rolling back to 0.9.12 needs no schema change, no queue drain and no change to
the values; [Release identity](#release-identity) describes it.

Chart `0.9.12-rc.1` was the release candidate for `0.9.12` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.12` with
`helm upgrade` and `--version 0.9.12`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.12` is built from the `0.9.12-rc.1` source plus the
release notes and the in-app release notes.

Release 0.9.12 adds no migration and no background task compared with 0.9.11.
Its chart's templates, schema, values and Secrets are those of 0.9.11, so
upgrade from 0.9.11 with `helm upgrade` and `--version 0.9.12` without
stopping the workers and without changing the values. The ConfigMaps stay the
same. Only the images and the version change, and every image digest changes
because every release rebuilds all its images. The `web` image formats dates
on the
capacity screens and on Workshops in the language picked in Hangar instead of
the browser's, and wraps the Workshop summary in a work item's properties
instead of cutting off its dates. The `api` code is unchanged apart from its
tests, and the `space`, `admin`, `live` and `proxy` code is unchanged. The
[release notes](../releases/hangar-v0.9.12.md) list every change. From a
release older than 0.9.11, including 0.9.11-rc.1, read the 0.9.11 paragraph
below first. Rolling back to 0.9.11 needs no schema change, no queue drain and
no change to the values; [Release identity](#release-identity) describes it.

Chart `0.9.11-rc.1` was the release candidate for `0.9.11` and is superseded
by it; do not install it, and upgrade an installation on it to `0.9.11` with
`helm upgrade` and `--version 0.9.11`. The upgrade needs no change to the
values, runs no migration and needs no worker stop; only the images and the
version change. `0.9.11` is built from the `0.9.11-rc.1` source plus the
release notes and the in-app release notes.

Release 0.9.11 adds no migration and no background task compared with
0.9.10. Its chart's templates, schema, values and Secrets are those of 0.9.10,
so upgrade from 0.9.10 with `helm upgrade` and `--version 0.9.11` without
stopping the workers and without changing the values. The ConfigMaps stay the
same. Only the images and the version change, and every image digest changes
because every release rebuilds all its images. The `web`, `space`, `admin` and
`live` images carry axios 1.21.0, domutils 4.1.0 and sanitize-html 2.18.2,
raised past advisories that do not affect Hangar, which also clears the image
scan findings for axios 1.20.0 and domutils 4.0.2 in the `0.9.10` `live` and
`space` images; the `web` image's build identity
dialog names Plane 1.5.3 (`940e27cb`), the new upstream base, which brings no
code change. The `api` and `proxy` code is unchanged. The
[release notes](../releases/hangar-v0.9.11.md) give the reason each
advisory, and each of the nine upstream advisories published with Plane
1.5.3, does not affect Hangar. From a release older than 0.9.10, including
0.9.10-rc.1, read the 0.9.10 paragraph below first. Rolling back to 0.9.10
needs no schema change, no queue drain and no change to the values;
[Release identity](#release-identity) describes it.

Release 0.9.10 adds two migrations compared with 0.9.9,
`ext.0040_checklist_due_date_source` and
`ext.0041_checklist_due_date_source_db_default`, no `db` or `license`
migration and no background task. Its chart's templates, schema, values and
Secrets are those of 0.9.9, so upgrade from 0.9.9 with `helm upgrade` and
`--version 0.9.10` without stopping the workers and without changing the
values. Every release rebuilds all its images, so every image digest changes.
Compared with 0.9.9, the images carry what the 0.9.10-rc.1 paragraph below
describes; compared with 0.9.10-rc.1, the chart is unchanged and the `api`
image applies the default checklist on a type change or intake acceptance
with a no-key row lock on the work item, so it no longer deadlocks with the
work item's activity task. Read the upgrade notes in the
[release notes](../releases/hangar-v0.9.10.md) before you upgrade: the app API
refuses a Workshop without an active-trainer assignee; the first reconciler
run withdraws the calendar invitations of archived Workshops' sessions that
have not started and deleted Workshops' sessions that have not ended;
restricted guests lose access to other people's Workshop schedules and the
planner; the default checklist is applied on every creation route; and
refused schedules carry a stable `code`. From a release older than 0.9.9,
including 0.9.9-rc.1, read the 0.9.9 paragraph below first. Rolling back to
0.9.9 needs no schema change, no queue drain and no change to the values;
[Release identity](#release-identity) describes it.

Release 0.9.10-rc.1 adds two migrations compared with 0.9.9,
`ext.0040_checklist_due_date_source` and
`ext.0041_checklist_due_date_source_db_default`, which the release's
migration Job applies in seconds, and no database or license migration and no background
task. Its chart's templates, schema, values and Secrets are those of 0.9.9, so
upgrade from 0.9.9 with `helm upgrade` and `--version 0.9.10-rc.1` without
stopping the workers and without changing the values; Helm does not select a
release candidate otherwise. The ConfigMaps stay the same; the chart already
sets `LIVE_BASE_URL`, which Compose and the all-in-one image now default.
Only the images and the version change, and every image digest changes
because every release rebuilds all its images. Read the upgrade notes in the
[release notes](../releases/hangar-v0.9.10.md) first: the app API now
refuses a Workshop without an active-trainer assignee and the planner a
trainer who cannot hold work in the project; archived and deleted Workshops
free trainer time, and the first reconciler run withdraws the calendar
invitations of sessions not yet started (archived) or not yet ended (deleted);
the notes give a read-only query to count them first, and sessions in progress
and past events keep theirs; restricted guests get 403 or
404 for other people's Workshop schedules and cannot open the planner; the
default checklist is applied on every creation route, intake acceptance
included; and the v1 API gains GET, PUT and DELETE on a Workshop's schedule,
with PUT left out of the published schema; refused schedules carry a stable
`code` and `params`; and a project copy turns a Workshop that would have no
trainer into a Task. The `api` image also ships
`migrations_lockfile.txt`, so `makemigrations --check` works in it, and the
calendar picker shows trainers' selections again after a `SECRET_KEY`
rotation. The `web` image carries the Workshop Planner changes, its translation into
all 19 locales, the command palette entry and the build
identity dialog with the commit of the v1.5.2 tag; `space` carries parse5
8.1.1. The `proxy` code is unchanged. From a release older than 0.9.9,
including 0.9.9-rc.1, read the 0.9.9 paragraph below first. Rolling back to
0.9.9 needs no schema change, no queue drain and no change to the values;
[Release identity](#release-identity) describes it.

Release 0.9.9 adds no database or license migration compared with 0.9.8, and
no background task. Its chart's templates, schema, values and Secrets are
those of 0.9.8, so upgrade from 0.9.8 with `helm upgrade` and
`--version 0.9.9` without stopping the workers and without changing the
values. Every release rebuilds all its images, so every image digest changes.
Compared with 0.9.8, the images carry what the 0.9.9-rc.1 paragraph below
describes; compared with 0.9.9-rc.1, the chart and the application code are
unchanged. Read the upgrade notes in the
[release notes](../releases/hangar-v0.9.9.md) before you upgrade: with
`externalServices.objectStorage.pathStyle: false`, work item export download
links are signed for `externalServices.objectStorage.region`; adding work
items to a module through the v1 API records activity, notifies subscribers
and takes at most 1000 work items per request; and more invalid API requests
get 400. From a release older than 0.9.8, including 0.9.8-rc.1, read the 0.9.8
paragraph below first. Rolling back to 0.9.8 needs no schema change, no queue
drain and no change to the values; [Release identity](#release-identity)
describes it.

Release 0.9.9-rc.1 adds no database or license migration compared with
0.9.8, and no background task. Its chart's templates, schema, values and
Secrets are those of 0.9.8, so upgrade from 0.9.8 with `helm upgrade` and
`--version 0.9.9-rc.1` without stopping the workers and without changing the
values; Helm does not select a release candidate otherwise. The ConfigMaps
stay the same; only the images and the version change, and every image digest
changes because every release rebuilds all its images. Read the upgrade notes
in the [release notes](../releases/hangar-v0.9.9.md) first: with
`externalServices.objectStorage.pathStyle: false`, work item export download
links are now signed for `externalServices.objectStorage.region`, so check
that it names the bucket's region; adding work items to a module through the
v1 API records activity, notifies subscribers and takes at most 1000 work
items per request; and more invalid API requests get 400 instead of a server
error. `MINIO_ENDPOINT_SSL` does not affect the chart, which always renders a
public endpoint. The `api` image also sanitizes rich text in activity and
webhook values as stored text is sanitized. The `web` image starts the phone
sidebar collapsed and carries the label group, theme colour, upload name and
roles request fixes; `web`, `space` and `admin` carry the translations that
name Hangar in every locale. The `proxy` code is unchanged. From a release
older than 0.9.8, including 0.9.8-rc.1, read the 0.9.8 paragraph below first.
Rolling back to 0.9.8 needs no schema change, no queue drain and no change to
the values; [Release identity](#release-identity) describes it.

Release 0.9.8 adds no database or license migration compared with 0.9.7, and
no background task. Its chart's templates, schema, values and Secrets are
those of 0.9.7, so upgrade from 0.9.7 with `helm upgrade` and
`--version 0.9.8` without stopping the workers and without changing the
values. Every release rebuilds all its images, so every image digest changes.
Compared with 0.9.7, the images carry what the 0.9.8-rc.1 paragraph below
describes; compared with 0.9.8-rc.1, the chart and the application code are
unchanged. Read the upgrade notes in the
[release notes](../releases/hangar-v0.9.8.md) before you upgrade: GitHub,
GitLab and Gitea accept sign-ins only while the provider is switched on in God
Mode; points estimate values that are not numbers are refused; and a v1 API
intake item with a name over 255 characters gets 400. From a release older
than 0.9.7, including 0.9.7-rc.1, read the 0.9.7 paragraph below first.
Rolling back to 0.9.7 needs no schema change, no queue drain and no change to
the values; [Release identity](#release-identity) describes it.

Release 0.9.8-rc.1 adds no database or license migration compared with
0.9.7, and no background task. Its chart's templates, schema, values and
Secrets are those of 0.9.7, so upgrade from 0.9.7 with `helm upgrade` and
`--version 0.9.8-rc.1` without stopping the workers and without changing the
values; Helm does not select a release candidate otherwise. The ConfigMaps
stay the same; only the images and the version change, and every image digest
changes because every release rebuilds all its images. Read the upgrade notes
in the [release notes](../releases/hangar-v0.9.8.md) first: GitHub,
GitLab and Gitea now accept sign-ins only while the provider is switched on
under **Authentication** in God Mode, so an instance that has a provider's
credentials stored but never switched it on stops accepting its sign-ins until
an administrator switches it on; with the default `SKIP_ENV_VAR=1`, setting
`IS_GITHUB_ENABLED`, `IS_GITLAB_ENABLED` or `IS_GITEA_ENABLED` on an existing
instance has no effect. The `api` image also refuses points estimate values
that are not numbers (400) and counts stored ones as 0, and answers 400 to a
v1 API intake item whose name is longer than 255 characters. The `web` image
carries the Plane 1.5.2 phone layout, keeps expanded sub-work item rows per
user across a refresh, and carries the attachment, dialog, editor link and
translation fixes; `space` and `admin` carry the translations. The `proxy`
code is unchanged. From a release older than 0.9.7, including 0.9.7-rc.1, read
the 0.9.7 paragraph below first. Rolling back to 0.9.7 needs no schema change,
no queue drain and no change to the values; [Release identity](#release-identity)
describes it.

Release 0.9.7 adds no database or license migration compared with 0.9.6, and
no background task. Its chart is that of 0.9.7-rc.1: it adds
`live.shutdownTimeoutSeconds` (default `50`, 3 to 300) and refuses to render
unless that value is at least 2 s below
`podDefaults.terminationGracePeriodSeconds` (default `60`), so if your values
set a grace period below 52 s, lower `live.shutdownTimeoutSeconds` with it
first. Then upgrade from 0.9.6 with `helm upgrade` and `--version 0.9.7`
without stopping the workers. Every release rebuilds all its images, so every
image digest changes. Compared with 0.9.6, the images carry what the
0.9.7-rc.1 paragraph below describes; compared with 0.9.7-rc.1, the chart and
the application code are unchanged. Read the upgrade notes in the
[release notes](../releases/hangar-v0.9.7.md) before you upgrade: each
administrator is signed out of God Mode once; restricted guests and former
members see less; the Spaces short link works only for signed-in project
members; and several project, invitation and cycle writes now answer 400. From
a release older than 0.9.6, including 0.9.6-rc.1 and 0.9.6-rc.2, read the
0.9.6 paragraph below first. Rolling back to 0.9.6 needs no schema change, no
queue drain and no change to the values; [Release identity](#release-identity)
describes it.

Release 0.9.7-rc.1 adds no database or license migration compared with
0.9.6, and no background task. Its chart adds one value,
`live.shutdownTimeoutSeconds` (default `50`, 3 to 300), which renders as
`LIVE_SHUTDOWN_TIMEOUT_SECONDS` in the Live ConfigMap; the rest of its
templates, schema, values and Secrets are those of 0.9.6. The chart refuses to
render unless that value is at least 2 s below
`podDefaults.terminationGracePeriodSeconds` (default `60`), so if your values
set a grace period below 52 s, lower `live.shutdownTimeoutSeconds` with it
first. Then upgrade from 0.9.6 with `helm upgrade` and `--version 0.9.7-rc.1`
without stopping the workers; Helm does not select a release candidate
otherwise. Every release rebuilds all its images, so every image digest
changes. The `api` image applies the restricted-guest rule to analytics,
epics, reactions, notifications, the activity feed, the dashboard, recents,
page images, relations and search; a work item link to a project the caller
is not a member of answers 404 instead of 403. It limits page re-parenting,
cycle updates, v1 cycle owners, project member roles, guest project leads,
estimates, work item deletes, workspace views, project labels and intake
updates to the roles that own them, and several of these now answer 400 where
they were accepted or answered a server error before. Older assets attached to
a work item or comment follow that work item's project; published boards show
a visitor only their own intake items; reactions must be emoji; and the API
activity log records only requests with a valid API key. The Spaces short link
`/<workspace>/<project>` works only for a signed-in project member; share the
board link `/issues/<anchor>` instead. The `live` image closes a collaboration
socket on which no page is authorized within 10 s, limits frames to 10 MiB and
stops as [Live shutdown](#live-shutdown) describes; the `web` and `space`
images carry the editor and page changes the
[release notes](../releases/hangar-v0.9.7.md) list, with its upgrade
notes. On God Mode paths the `api` image honours only sessions that the God
Mode sign-in marked, so each administrator is signed out of God Mode once
after the upgrade and signs in again; application sessions are not affected.
Sign-in and email-change codes have 8 digits; signing in no longer applies
project invitations, which the invitee accepts with the link; creating
invitations with a malformed list or a role other than 5, 15 or 20 answers
400; `next_path` is checked after decoding; and `create_instance_admin`
refuses an account whose email address is not verified unless
`--allow-unverified-email` is passed. The `web` image shows a malformed
invitation link as not active, and the `admin` image's God Mode sign-in and
setup forms no longer show text from the address and name the real setup
errors. The `proxy` code is unchanged.

From a release older than 0.9.6, including 0.9.6-rc.1 and 0.9.6-rc.2, read
the 0.9.6 paragraph below first. Rolling back to 0.9.6 needs no schema change,
no queue drain and no change to the values;
[Release identity](#release-identity) describes it.

Release 0.9.6 adds no database or license migration compared with 0.9.5, and
no background task. Its chart is that of 0.9.6-rc.2, whose templates, schema,
values and Secrets are those of 0.9.5, so upgrade from 0.9.5 with
`helm upgrade` and `--version 0.9.6` without stopping the workers and without
changing the values; the ConfigMaps stay the same. Every release rebuilds all
its images, so every image digest changes. Compared with 0.9.5, the images
carry what the 0.9.6-rc.2 and 0.9.6-rc.1 paragraphs below describe; compared
with 0.9.6-rc.2, the chart and the application code are unchanged. Read the
upgrade notes in the [release notes](../releases/hangar-v0.9.6.md) before you
upgrade: a workspace invitation is accepted from the invitations list, during
onboarding or at sign-in only by an account with a verified email address, and
otherwise with the link in the invitation email; and the first time an account
proves its email address, every session of the account ends, every personal
API token it has is deactivated and, after a sign-in, its password is
replaced, so integrations and CI that use a personal API token of such an
account stop working at that moment without warning. Rotate those tokens on
purpose. Instance administrators are exempt. A Compose upgrade test of a
populated installation from 0.9.5 to 0.9.6-rc.1 passed, and so did one from
0.9.6-rc.1 to 0.9.6-rc.2, in which the invitation, account, project
publishing and page rules held; a deactivated personal API token was refused
with 403. The test found no new limitation. From a release older than 0.9.5, including 0.9.5-rc.1, read the 0.9.5
paragraph below first. Rolling back to 0.9.5 needs no schema change, no queue
drain and no change to the values, and it does not undo what 0.9.6 did to
accounts; [Release identity](#release-identity) describes it.

Release 0.9.6-rc.2 replaces 0.9.6-rc.1 and adds no database or license
migration and no background task compared with 0.9.6-rc.1 or 0.9.5. Its chart's
templates, schema, values and Secrets are those of 0.9.5, so upgrade from 0.9.5
or 0.9.6-rc.1 with `helm upgrade` and `--version 0.9.6-rc.2` without stopping
the workers and without changing the values; only the images and the version
change, and the ConfigMaps stay the same. Compared with 0.9.6-rc.1, the `api`
and `web` code change. The `api` image accepts a workspace invitation from the
invitations list, during onboarding or at sign-in only for an account whose
email address is verified; otherwise the invitee accepts with the link in the
invitation email, whose token is the proof. The invitations list no longer
returns the token or the invite link. Accounts created with a password,
accounts whose address was changed before this release and the instance
administrator created at setup are not verified; a sign-in with an email code
or a password reset verifies them. No data migration marks any account
verified. With `ENABLE_SIGNUP` off, a password sign-up has to carry the
invitation token, which the invite link brings to the form. Publishing a
project, changing its publish settings and unpublishing it need the project
admin role; page create and update ignore `is_locked`, `archived_at` and the
audit fields; and only a page's owner or a project admin may lock it. The `web`
image keeps the invite link through sign-in and sign-up. The first time an
account proves its email address (an email code, a provider sign-in or a
password reset), every session of the account ends and every personal API token
it has is deactivated, and a sign-in proof also replaces the password, so the
user sets a new one; instance administrators are exempt. Integrations and CI
that use a personal API token of such an account stop working at that moment
without warning: rotate those tokens on purpose. Promoting an account to
instance administrator through the API needs a verified email address, and a
confirmed email change ends every session. The `live`, `space`, `admin` and
`proxy` code is that of 0.9.6-rc.1. From 0.9.5, the upgrade also brings what
the 0.9.6-rc.1 paragraph below describes. The [0.9.6 release
notes](../releases/hangar-v0.9.6.md) list the upgrade notes as released.
Rolling back to 0.9.5 needs no schema change, no queue drain and no change to
the values; [Release identity](#release-identity) describes it. 0.9.6-rc.1 is
not a rollback target.

Release 0.9.6-rc.1 adds no database or license migration compared with
0.9.5, and no background task. Its chart's templates, schema, values and
Secrets are those of 0.9.5, so upgrade from 0.9.5 with `helm upgrade` and
`--version 0.9.6-rc.1` without stopping the workers and without changing the
values; Helm does not select a release candidate otherwise. The ConfigMaps
stay the same; only the images and the version change, and every image digest
changes because every release rebuilds all its images. Of the application
code, only `web` changes. When the network comes back, the web app reloads
the workspace's member information behind the open screen instead of
replacing it with a spinner, so after the live server closes a page as too
large or nested too deeply, nothing reconnects the page until it is reloaded
or another page is opened, and the limit banner stays; this fixes the 0.9.5
limitation the 0.9.5 paragraph below describes. When that reload, or any other,
finds that the user is no longer a member of the workspace (an empty
membership, or a 403 or 404), the web app forgets the user's roles in that
workspace and shows "Not Authorized!"; a request that only fails keeps what is
shown. Every copy of picomatch is pinned within its release line, 2.3.2 or
4.0.7, and postcss moves from 8.5.25 to 8.5.35; `web`, `space` and `live`
ship postcss through sanitize-html, Vite builds the `web`, `admin` and `space`
front ends with both, and `live` carries picomatch 4.0.7. No
advisory affects the releases they replace; the
[release notes](../releases/hangar-v0.9.6-rc.1.md) say where each reaches the
images. The `api` and
`proxy` code is unchanged, and the all-in-one image bundles the others. From a
release older than 0.9.5, including 0.9.5-rc.1, read the 0.9.5 paragraph below
first. Rolling back to 0.9.5 needs no schema change, no queue drain and no
change to the values; [Release identity](#release-identity) describes it.

Release 0.9.5 adds no database or license migration compared with 0.9.4, and
no background task. Its chart is that of 0.9.5-rc.1, whose templates, schema,
values and Secrets are those of 0.9.4, so upgrade from 0.9.4 with
`helm upgrade` and `--version 0.9.5` without stopping the workers and without
changing the values; the ConfigMaps stay the same. Every release rebuilds all
its images, so every image digest changes. Compared with 0.9.4, the images
carry what the 0.9.5-rc.1 paragraph below describes; compared with
0.9.5-rc.1, the chart and the application code are unchanged. A Compose
upgrade test of a populated installation from 0.9.4 to 0.9.5-rc.1 passed:
after a page nested too deeply and a page over the size limit were closed by
the live server, the limit banner showed from the close itself and no save
request was sent in 120 seconds, and after a successful Ctrl+S the saving
notice replaced the banner and stayed while the autosave ran. The same test
found one limitation: after such a close, the browser reconnects to the live
server when the network comes back; the live server stores the page again,
the API refuses it once and the live server closes it again, hiding the limit
banner for about ten seconds. The browser sends no save request and nothing
loops. The [release notes](../releases/hangar-v0.9.5.md) describe it. From a
release older than 0.9.4, including 0.9.4-rc.1 and 0.9.4-rc.2, read the 0.9.4
paragraph below first. Rolling back to 0.9.4 needs no schema change, no queue
drain and no change to the values; [Release identity](#release-identity)
describes it.

Release 0.9.5-rc.1 adds no database or license migration compared with
0.9.4, and no background task. Its chart's templates, schema, values and
Secrets are those of 0.9.4, so upgrade from 0.9.4 with `helm upgrade` and
`--version 0.9.5-rc.1` without stopping the workers and without changing the
values; Helm does not select a release candidate otherwise. The ConfigMaps
stay the same; only the images and the version change, and every image digest
changes because every release rebuilds all its images. Of the application
code, only `web` changes: after the live server closes a page as too large or
nested too deeply, the web app makes no automatic save attempt and shows the
limit banner when the server closes the page; once Ctrl+S saves the reduced
page, the notice "Changes are being saved. Reload the page to resume live
collaboration." shows while the 30-second autosave runs. Live collaboration on
that page stays off until it is reloaded. The `web`, `admin` and `space` front
ends are built with Vite 8.2.6, and the `live` image carries semver 7.8.6;
the [0.9.5 release notes](../releases/hangar-v0.9.5.md) explain why the
releases they replace never affected a running deployment, and describe the
save behaviour as released. The `api` and `proxy` code is
unchanged, and the all-in-one image bundles the others. From a release older
than 0.9.4, including 0.9.4-rc.1 and 0.9.4-rc.2, read the 0.9.4 paragraph
below first. Rolling back to 0.9.4 needs no schema change, no queue drain and
no change to the values; [Release identity](#release-identity) describes it.

Release 0.9.4 adds no database or license migration compared with 0.9.3. Its
chart is that of 0.9.4-rc.1 and 0.9.4-rc.2: the two new values,
`application.unboundImageSweep` and `application.issueExportRateLimit`, and
the cap of 999999 on every rate count, which the 0.9.4-rc.1 paragraph below
describes. It adds no background task, so upgrade from 0.9.3 with
`helm upgrade` and `--version 0.9.4` without stopping the workers. No change
to the values is required unless a rate in them has a count above 999999; the
new ConfigMap checksum restarts the API, Live, worker and scheduler Pods once.
Every release rebuilds all its images, so every image digest changes.
Compared with 0.9.3, the images carry what the 0.9.4-rc.1 and 0.9.4-rc.2
paragraphs below describe; compared with 0.9.4-rc.2, the chart and the
application code are unchanged. A Compose upgrade test of a populated
installation from 0.9.3 to 0.9.4-rc.1 passed. A populated upgrade from
0.9.4-rc.1 to 0.9.4-rc.2 was tested, and the save loop is gone in every
scenario: a page nested too deeply and a 2.4 MB page each sent 1 refused save
in 120 seconds, the fallback save's one automatic attempt, a locked page sent 1 and stopped, a read-only guest sent none
while the live server restarted, and with the API down the retries backed off
after 2, 4, 8, 16 and 32 seconds and the warning showed from the fifth
failure. From any release or candidate
before 0.9.4-rc.1, the upgrade to 0.9.4 also adds the two ConfigMap keys,
restarts those Pods once and applies the rate cap; where a candidate paragraph
above, other than the 0.9.4 one, says only the images change, those are the
other changes. The [release notes](../releases/hangar-v0.9.4.md) list the API
behaviour changes and how to find stored pages nested too deeply to save. From
a release older than 0.9.3, including 0.9.3-rc.1, read the 0.9.3 paragraph
below first. Rolling back to 0.9.3 needs no schema change and no queue drain,
but the two new values must leave your values first;
[Release identity](#release-identity) describes it.

Release 0.9.4-rc.2 replaces 0.9.4-rc.1 and changes only the `web` code: after
the live server closes a page as too large or nested too deeply, the web app no
longer re-sends it in a loop and shows the limit banner; once Ctrl+S saves the
reduced page, it saves again every 30 seconds. Its fallback save stops on a
refusal the API will repeat, backs off on other failures, clears its warning
banners when live sync returns, and never runs on a page the user cannot edit
(a viewer or guest, a locked or archived page), which before sent a burst of
refused saves whenever the live connection dropped. The chart, its values and the `api`, `live`, `space`,
`admin` and `proxy` code are those of 0.9.4-rc.1, so upgrade an installation on
0.9.4-rc.1 with `helm upgrade` and `--version 0.9.4-rc.2`: only the images
and the version change, and the values need no change. From 0.9.3, the upgrade
brings everything the 0.9.4-rc.1 paragraph below describes, with
`--version 0.9.4-rc.2`. The
[0.9.4 release notes](../releases/hangar-v0.9.4.md) describe the save
behaviour as released. Rolling back to 0.9.3 works as the 0.9.4-rc.1 paragraph below
describes; 0.9.4-rc.1 is not a rollback target.

Release 0.9.4-rc.1 adds no database or license migration compared with 0.9.3.
The chart adds two values to the API ConfigMap: `application.unboundImageSweep`
renders `UNBOUND_IMAGE_SWEEP` (`"off"`, `dry-run` or `"on"`, default `dry-run`)
and `application.issueExportRateLimit` renders `ISSUE_EXPORT_RATE_LIMIT`
(default `10/hour`), as
[Unbound-image sweep and work item export rate](#unbound-image-sweep-and-work-item-export-rate)
describes. Their defaults are the API's own, so an upgrade with unchanged values
changes no behaviour, but the new ConfigMap checksum restarts the API, Live,
worker and scheduler Pods once. The schema now caps the count of every rate
value at 999999, and the API refuses a larger count, more than three leading
zeros or a period word longer than 16 letters in any rate variable at startup,
naming the setting; `helm upgrade` refuses such a value in your values before
anything changes. The release adds no background task, so upgrade from 0.9.3
with `helm upgrade` and `--version 0.9.4-rc.1` without stopping the workers;
Helm does not select a release candidate otherwise. No change to the values is
required unless a rate in them has a count above 999999. Every release
rebuilds all its images, so every image digest
changes. Of the application code, `api`, `web` and `live` change, and the
all-in-one image bundles them. The `api` image refuses JSON nested deeper than
256 levels before parsing it: a request body with 400 (`json_too_deep`), a
form or multipart JSON value as a validation error of its field. It bounds the
nesting of filters, import configurations and identity provider responses the
same way, and of ID tokens and security-key responses at 32 levels, returns fixed text for JSON parse errors, caps rate
counts and stores a database error's type once in an email notification's
last error. `live` reports a page save refused as nested too deeply and closes
the session, and `web` shows a banner for it in every language. The `space`,
`admin` and `proxy` code is unchanged. The
[release notes](../releases/hangar-v0.9.4-rc.1.md) list the API behaviour
changes and how to find stored pages nested too deeply to save. From a release
older than 0.9.3, including 0.9.3-rc.1, read the 0.9.3 paragraph below first.
Rolling back to 0.9.3 needs no schema change and no queue drain, but the two
new values must leave your values first; [Release identity](#release-identity)
describes it.

Release 0.9.3 adds no database or license migration compared with 0.9.2. Its
chart is that of 0.9.3-rc.1, whose one change compared with 0.9.2,
`evaluation-postgresql.args`, the paragraph below describes. It adds
one scheduled task without arguments, which older workers discard, so upgrade
from 0.9.2 with `helm upgrade` and `--version 0.9.3` without stopping the
workers. No change to the values is required. Every release rebuilds all its
images, so every image digest changes. Compared with 0.9.2, the images carry
what the 0.9.3-rc.1 paragraph below describes; compared with 0.9.3-rc.1, the
chart and the application code are unchanged. A Compose upgrade test of a
populated installation from 0.9.2 to 0.9.3-rc.1 passed. From any release or
candidate before 0.9.3-rc.1, the upgrade to 0.9.3 also restarts the evaluation
PostgreSQL with the two logging options; where a candidate paragraph above,
other than the 0.9.3-rc.1 one, says only the images change, that restart is
the one other change. The
[release notes](../releases/hangar-v0.9.3.md) list the API behaviour changes
and what happens to export files written before the upgrade. From a release
older than 0.9.2, including 0.9.2-rc.1, read the 0.9.2 paragraph below first.
Rolling back to 0.9.2 needs no schema change and no queue drain;
[Release identity](#release-identity) lists what the rollback brings back.

Release 0.9.3-rc.1 adds no database or license migration compared with 0.9.2.
The chart changes in one value: `evaluation-postgresql.args` starts the
evaluation profile's PostgreSQL with `log_min_error_statement=panic` and
`log_error_verbosity=terse`, so a failed statement is logged without its text
or the rejected row's values; `helm upgrade` restarts that PostgreSQL with
them, and existing volumes get them too. Keep both options if you override
`evaluation-postgresql.args`. The templates, schema and Secrets are those of
0.9.2, and the production profile renders as before; set the same two
settings on its external database, as [Database error logging](#database-error-logging)
describes. The chart sets neither `UNBOUND_IMAGE_SWEEP` nor
`ISSUE_EXPORT_RATE_LIMIT`, so a Kubernetes installation runs the unbound-image
sweep in `dry-run`, which only logs, and limits each user to 10 work item
exports an hour. The release adds one scheduled task, `delete_unbound_images`,
which takes no arguments, so upgrade from 0.9.2 with `helm upgrade` and
`--version 0.9.3-rc.1` without stopping the workers; Helm does not select a
release candidate otherwise. No change to the values is required. Every
release rebuilds all its images, so every image digest changes. Of the
application code, `api`, `web`, `space` and `admin` change, and the
all-in-one image bundles them. The `api` image stores export files without an
ACL (an unsigned request gets 403 unless the bucket's own policy grants
anonymous read, which no Hangar chart sets) and limits exports per user, keeps the row values that database errors quote
out of its logs, the messages of exceptions it raises from a caught database
error and the error texts it stores for
failed project copies, exports and email notifications, sends loggers the configuration does not name to the filtered console
handler at `WARNING` and above, saves only the sign-in columns of the user
row, counts in `sub_issues_count` only the sub-work items the caller can list,
answers 400 to malformed date filters, hides the bookkeeping keys of
`storage_metadata`, keeps edits made while a page is duplicated, and adds the
unbound-image sweep. The `web` and `space` images remove an image whose upload
fails and say so, `web` shows "Forgot your password?" only when the instance
can send email, and `web`, `space` and `admin` no longer raise an unhandled
error for a failed action shown as a message. The `live` and `proxy` code is
unchanged. The [release notes](../releases/hangar-v0.9.3-rc.1.md) list the API
behaviour changes and what happens to export files written before the
upgrade. From a release older than 0.9.2, including 0.9.2-rc.1, read the 0.9.2
paragraph below first. Rolling back to 0.9.2 needs no schema change and no
queue drain; [Release identity](#release-identity) lists what the rollback
brings back.

Release 0.9.2 adds no database or license migration compared with 0.9.1 and
changes nothing in the chart: its templates, values, schema and Secrets are
those of 0.9.1. It adds no background task, so upgrade from 0.9.1 with
`helm upgrade` and `--version 0.9.2` without stopping the workers. No change to
the values is required. Every release rebuilds all its images, so every image
digest changes. Compared with 0.9.1, the images carry what the 0.9.2-rc.1
paragraph below describes; compared with 0.9.2-rc.1, the chart and the
application code are unchanged. The
[release notes](../releases/hangar-v0.9.2.md) list the changes that v1 API
clients see. From a release older than 0.9.1, including 0.9.1-rc.1, read the
0.9.1 paragraph below first. Rolling back to 0.9.1 needs no schema change, no
change to the values and no queue drain; [Release identity](#release-identity)
lists what the rollback brings back.

Release 0.9.2-rc.1 adds no database or license migration compared with 0.9.1
and changes nothing in the chart: its templates, values, schema and Secrets
are those of 0.9.1. It adds no background task, so upgrade from 0.9.1 with
`helm upgrade` and `--version 0.9.2-rc.1` without stopping the workers; Helm
does not select a release candidate otherwise. No change to the values is
required. Every release rebuilds all its images, so every image digest
changes. Of the application code, only `api` and `proxy` change, and the
all-in-one image bundles both. The `api` image returns a person's email
address in any v1 response, at any `expand=` depth and in intake
`source_email` and invitations, only to an active workspace member above
guest, and always the caller's own; a workspace guest's API key no longer gets
other people's addresses, and now gets its own from the project member
endpoints. Webhook payloads still carry addresses. The `proxy` image, which
the chart does not deploy, moves to Caddy 2.11.9 for Compose, Swarm and the
all-in-one image; on Kubernetes the ingress or gateway applies the upload
limit. The `web`, `admin`, `space` and `live` code is unchanged. The
[release notes](../releases/hangar-v0.9.2-rc.1.md) list the changes that v1
API clients see. From a release older than 0.9.1, including
0.9.1-rc.1, read the 0.9.1 paragraph below first. Rolling back to 0.9.1 needs
no schema change, no change to the values and no queue drain;
[Release identity](#release-identity) lists what the rollback brings back.

Release 0.9.1 adds no database or license migration compared with 0.9.0 and
changes nothing in the chart: its templates, values, schema and Secrets are
those of 0.9.0. It adds no background task, so upgrade from 0.9.0 with
`helm upgrade` and `--version 0.9.1` without stopping the workers. No change to
the values is required. Every release rebuilds all its images, so every image
digest changes. Compared with 0.9.0, the images carry what the 0.9.1-rc.1
paragraph below describes. Compared with 0.9.1-rc.1, the chart is unchanged and
only the `api` code changes, in the `api` image and the all-in-one image that
bundles it: a sign-in without a `User-Agent` header, an OIDC or SAML sign-in
whose provider sends no name or avatar, and a sign-in with attribute sync on
whose provider sends no avatar no longer fail with a 500 that writes the
account's row to the database log. The missing value is stored as empty, and the
recorded `User-Agent` is trimmed and cut to 512 characters. The [release
notes](../releases/hangar-v0.9.1.md) list the API changes that clients see. From
a release older than 0.9.0, including 0.9.0-rc.1 and 0.9.0-rc.2, read the 0.9.0
paragraph below first. Rolling back to 0.9.0 needs no schema change, no change
to the values and no queue drain; [Release identity](#release-identity) lists
what the rollback brings back.

Release 0.9.1-rc.1 adds no database or license migration compared with 0.9.0
and changes nothing in the chart: its templates, values, schema and Secrets
are those of 0.9.0. It adds no background task, so upgrade from 0.9.0 with
`helm upgrade` and `--version 0.9.1-rc.1` without stopping the workers; Helm
does not select a release candidate otherwise. No change to the values is
required. Every release rebuilds all its images, so every image digest
changes. Of the application code, the `api` image lets a restricted guest
(a project guest with the project's guest access off) list only the sub-work
items they created, and only under a work item they created, and accepts the
sub-work item list's `group_by` only from a fixed set of keys. Project search
and the v1 project list, lite list and detail count only active memberships
and show public projects only to workspace members above guest. The workspace
estimates list follows the caller's role and is no longer cached. The v1
project member endpoints return `email` only to workspace members above guest
and list active project members only, the workspace user profile hides other
members' email from guests, and the connected-accounts API returns no
provider tokens. Link previews read at most 1 MiB of a page and 100 KiB of
its icon, a webhook delivery stores at most 10 KiB of the response, and both are
bounded in time, with new time limits on the two existing worker tasks. The v1
work item API applies `state`, `parent` and `type` as other names for
`state_id`, `parent_id` and `type_id` instead of ignoring them, and a v1
create without a type is checked with the project's default type. The `api`
image runs Django 5.2.20. The `web` and `space`
images read an editor image's asset key only from a UUID or a single plain
path segment and send no request otherwise. The `web`, `space`, `admin` and
`live` images carry `dompurify` 3.5.0, the `live` and `space` images `ws`
8.23.0 (and `live` 7.5.14), and the `proxy` image's Caddy `compress` v1.20.2.
Clients of the v1 API that use a workspace guest's key, read removed project
members or send `state`, `parent` or `type`, and scripts that read provider
tokens from the connected-accounts API, see these changes; the
[release notes](../releases/hangar-v0.9.1-rc.1.md) list them.
From a release older than 0.9.0, including 0.9.0-rc.1 and 0.9.0-rc.2, read
the 0.9.0 paragraph below first. Rolling back to 0.9.0 needs no schema change,
no change to the values and no queue drain; [Release identity](#release-identity)
lists what the rollback brings back.

Release 0.9.0 adds no database or license migration compared with 0.8.0 and
changes nothing in the chart: its templates, values, schema and Secrets are
those of 0.8.0. Upgrade from 0.8.0 with `helm upgrade` and `--version 0.9.0`
after stopping the `worker`, `mail-worker` and `import-worker` Deployments, as
[Workers before the API](operations.md#workers-before-the-api) describes: the
API hands forgotten-password requests to a background task that 0.8.0 workers
discard and log whole, email included. Every release rebuilds all its images,
so every image digest changes. Compared with 0.8.0, the images carry what the
0.9.0-rc.1 paragraph below describes, and the `web` image also makes its
sign-in, onboarding and workspace redirects once, after rendering, replacing
the history entry instead of adding one, and its sign-in shows a notice after a successful password reset,
as the 0.9.0-rc.2 paragraph below describes. Compared with 0.9.0-rc.2, the
chart and the application code are unchanged. The chart cannot set
`ACCOUNT_SIGNIN_RATE_LIMIT`, which stays at `20/hour` per email; automation
that signs in with an account's password reaches it quickly, so give such
automation an API key where it can use one. From a release older than 0.8.0,
including 0.8.0-rc.1, read the 0.8.0 paragraph below first. Rolling back to
0.8.0 needs no schema change and no change to the values, but the queue must
be drained first; [Release identity](#release-identity) lists the steps and
what the rollback brings back.

Release 0.9.0-rc.2 adds no database or license migration compared with 0.8.0
or 0.9.0-rc.1 and changes nothing in the chart: its templates, values, schema
and Secrets are those of 0.8.0. Upgrade from 0.8.0 as the 0.9.0-rc.1
paragraph below describes, stopping the `worker`, `mail-worker` and
`import-worker` Deployments first, with `--version 0.9.0-rc.2`; from
0.9.0-rc.1, run `helm upgrade` with `--version 0.9.0-rc.2` without that step.
Helm does not select a release candidate otherwise. Every release rebuilds all
its images, so every image digest changes. Compared with 0.9.0-rc.1, only the
`web` image carries code changes. In 0.9.0-rc.1, the web app could freeze for
a signed-in user on `/` (where every password sign-in ends) or on the sign-up,
forgot-password or reset-password page, and for an onboarded user on the
onboarding page: the user was sent to their workspace again and again, and the
workspace never opened. A signed-in user's direct links into a workspace, the
published boards and God Mode were not affected. The
`react-router` 8.5 update renders the outgoing page again during a
navigation, which exposed a redirect the web app made while rendering. The
`web` image now makes its sign-in, onboarding and workspace redirects once,
after rendering, and replaces the history entry instead of adding one, and keeps `react-router` at
8.5.1. Its sign-in also shows a notice after a successful password reset. The
`api`, `space`, `admin`, `live` and `proxy` code is unchanged since
0.9.0-rc.1. Compared with 0.8.0, the release also carries everything the
0.9.0-rc.1 paragraph below describes. The chart cannot set
`ACCOUNT_SIGNIN_RATE_LIMIT`, which stays at `20/hour` per email; automation
that signs in with an account's password reaches it quickly, so give such
automation an API key where it can use one. From a release older than 0.8.0,
including 0.8.0-rc.1, read the 0.8.0 paragraph below first. Rolling back to
0.8.0 needs no schema change and no change to the values, but the queue must
be drained first; [Release identity](#release-identity) lists the steps and
what the rollback brings back.

Release 0.9.0-rc.1 adds no database or license migration compared with 0.8.0
and changes nothing in the chart: its templates, values, schema and Secrets
are those of 0.8.0. Its API hands forgotten-password requests to a new
background task, `send_password_reset_email`, so upgrade the workers before
the API: scale the `worker`, `mail-worker` and `import-worker` Deployments to 0
and wait for their pods to go, as
[Workers before the API](operations.md#workers-before-the-api) shows, then
upgrade from 0.8.0 with `helm upgrade` and `--version 0.9.0-rc.1`; Helm does
not select a release candidate otherwise, and it restores the worker replica
counts on the new image. No change to the values is required. Every release
rebuilds all its images, so every image digest changes. Of the application
code, the `api` image limits sign-in, magic codes and God Mode sign-in per
submitted email (`ACCOUNT_SIGNIN_RATE_LIMIT`, `ACCOUNT_MAGIC_RATE_LIMIT`,
`ADMIN_SIGNIN_RATE_LIMIT`), forgotten-password requests per email
(`ACCOUNT_RESET_RATE_LIMIT`), new passwords from a reset link per address
(`PASSWORD_RESET_RATE_LIMIT`) and current-password checks per account
(`SESSION_PASSWORD_RATE_LIMIT`); the chart sets none of them, so they keep
their defaults (`20/hour`, `30/hour`, `10/hour`, `5/hour`, `10/minute`,
`10/hour`). It answers every forgotten-password request the same way and
mails a link only to an account that is not deactivated, not a bot and not
federated, the same rule a link must meet when it is used. It refuses a
malformed `CORS_ALLOWED_ORIGINS` entry at startup and never allows every
origin; the chart sets the list to the `publicUrl` origin, which passes. It
records the client address that `application.numProxies` selects, counted from
the right, and the rightmost `X-Forwarded-For` entry when it is unset, so set
it as [Client IP and rate limiting](#client-ip-and-rate-limiting) describes.
With `application.numProxies` set, its rate limits key an IPv6 client on its
/64; unset, they keep keying on the whole `X-Forwarded-For` header, and only the
Content-Security-Policy report cap is per /64. The chart cannot set
`THROTTLE_IPV6_PREFIX`, so the API uses 64. It checks every rate setting at
startup and applies the per-user upload limit to every route that stores a
file. The `web` and `space` images serve password reset pages that drop the
link from the address bar and send `Referrer-Policy: strict-origin`, and
`space` adds the published boards' forgot-password and reset pages. The `web`
and `admin` images log the requested path only, without query string or
Referer, instead of nginx's combined format; update log parsers that read it.
The `web`, `space` and `admin` images carry `react-router` 8.5.1. The `live`
and `proxy` code is unchanged. From a release older than 0.8.0, including
0.8.0-rc.1, read the 0.8.0 paragraph below first. Rolling back to 0.8.0 needs
no schema change and no change to the values, but the queue must be drained
first; [Release identity](#release-identity) lists the steps and what the
rollback brings back.

Release 0.8.0 adds no database or license migration compared with 0.7.0 and
changes nothing in the chart's templates or Secrets; its values schema checks
`contentSecurityPolicy.spaceFrameAncestors` as the 0.8.0-rc.1 paragraph below
describes. Check that value first if you set it, then upgrade from 0.7.0 with
`helm upgrade` and `--version 0.8.0`. No other action is required. Every
release rebuilds all its images, so every image digest changes. Compared with
0.7.0, the images carry what the 0.8.0-rc.1 paragraph below describes.
Compared with 0.8.0-rc.1, the chart is unchanged and only the `web` image
changes in behaviour: moving a workspace draft to a project works again, the
property values entered in the move dialog are saved on the new work item, and
saving a draft warns that drafts do not keep work item properties. Its new
translations also ship in the shared translation files of the `space` and
`admin` images. The `live`, `api` and `proxy` code is unchanged since
0.8.0-rc.1. The other change since 0.8.0-rc.1 concerns Docker Compose and
Docker Swarm only: their `space` service now receives
`HANGAR_SPACE_FRAME_ANCESTORS` from `plane.env`; the chart keeps setting it from
`contentSecurityPolicy.spaceFrameAncestors`. From a release older than 0.7.0,
including 0.7.0-rc.1 and 0.7.0-rc.2, read the 0.7.0 paragraph below first.
Rolling back to 0.7.0 needs no schema change and no change to the values;
[Release identity](#release-identity) lists what it brings back.

Release 0.8.0-rc.1 adds no database or license migration compared with 0.7.0
and changes nothing in the chart's templates or Secrets. Its values schema now
checks `contentSecurityPolicy.spaceFrameAncestors`: it accepts `'self'`,
`'none'` on its own, or `https://host[:port]` origins separated by single
spaces, as [Embedding published boards](#embedding-published-boards)
describes, and `helm upgrade` refuses any other value before anything is
applied. Check that value first if you set it: an `http://` origin, an address
with a path, a bare `*`, another keyword, or entries separated by commas or
semicolons must be corrected. Then upgrade from 0.7.0 with `helm upgrade` and
`--version 0.8.0-rc.1`; Helm does not select a release candidate otherwise. No
other action is required. Every release rebuilds all its images, so every
image digest changes. Of the application code, the `space` image sends the web
app's security headers on every page and data request, gives only board pages
the embedding list (every other Spaces page sends `frame-ancestors 'self'`),
shows a framed sign-in only as a button that opens a new tab, and adds
`X-Content-Type-Options` and `Referrer-Policy` to its static files; an
embedding page that sandboxes its frame needs `allow-popups` and
`allow-popups-to-escape-sandbox`. The `web`, `space` and `admin` images copy
over plain http, report whether each copy worked, and carry i18next 26.3.4.
The `web` image lets the create work item and intake dialogs take a pasted or
dropped image. The `api` image logs request paths without query strings,
redacts credentials in the API activity log and no longer stores response
bodies there, turns off explicitly the uvicorn and gunicorn access logs that
earlier releases left configured, keeps pending
images visible only to their uploader until they are bound, refuses bulk binds
that would move an image off another work item or draft (409 on a conflicting
concurrent bind), and limits uploads on the project asset endpoint to 60 a
minute per user by default (`ASSET_UPLOAD_RATE_LIMIT`, which the chart does
not set). API logs and activity log rows written before the upgrade are not
rewritten and may contain query strings, password-reset tokens in the path,
request bodies and response bodies; activity log rows
are deleted after their retention period, 14 days by default. The `live` and
`proxy` code is unchanged. From a release older than 0.7.0, including
0.7.0-rc.1 and 0.7.0-rc.2, read the 0.7.0 paragraph below first. Rolling back
to 0.7.0 needs no schema change and no change to the values;
[Release identity](#release-identity) lists what it brings back.

Release 0.7.0 adds no database or license migration compared with 0.6.0 and
changes nothing in the chart's templates, values or Secrets. Upgrade from 0.6.0
with `helm upgrade` and `--version 0.7.0`. Read the link change and the live
log note in the 0.7.0-rc.2 paragraph below first: the logs the `live` pods
wrote before the upgrade held full request headers and query strings, and the
steps after that paragraph apply. Every release rebuilds all its images, so
every image digest changes. Compared with 0.6.0, the images carry what the
0.7.0-rc.2 and 0.7.0-rc.1 paragraphs below describe. Compared with 0.7.0-rc.2,
only the `web` and `space` images carry a code change: after a callout colour
or an image alignment is picked, or the link preview or link edit view closes,
keyboard focus returns to the editor, or to the "Align image" button for an
image, so the next key is not lost and does not replace a selected image or
divider. The `live`, `api`, `admin` and `proxy` code is unchanged since
0.7.0-rc.2. From a release older than 0.6.0, including 0.6.0-rc.2, read the
0.6.0 paragraph below first. Rolling back to 0.6.0 needs no schema change and
no change to the values; [Release identity](#release-identity) lists what it
brings back.

Release 0.7.0-rc.2 adds no database or license migration compared with 0.6.0
or 0.7.0-rc.1 and changes nothing in the chart's templates, values or
Secrets. Upgrade from 0.6.0 or 0.7.0-rc.1 with `helm upgrade` and
`--version 0.7.0-rc.2`; Helm does not select a release candidate otherwise.
Read the link change and the live log note below first. Every release
rebuilds all its images, so every image digest changes. Compared with
0.7.0-rc.1, only the `web`, `space` and `live` images carry code changes. The
`live` image's request log now records only the method, the path without its
query string, the status, the timing and the `user-agent`, `content-type`,
`content-length` and `x-request-id` headers, and every entry the `live` server
writes through its logger, including the PDF export's, is scrubbed of
credentials before it is written. A few plain console lines from the
collaboration library bypass the logger. They carry error messages and stack
traces with connection and document identifiers and, for a failed load or
save, the API request's method, path and status; they do not contain request
headers, cookies or tokens.
Up to 0.7.0-rc.1, the `live` pods logged each request's full headers,
including the session cookie and the secret key the `api` sends, and its query
string. Logs written before the upgrade are not rewritten: treat the `live`
pods' earlier logs, and every copy your log pipeline or backups hold, as
sensitive and restrict who can read them. If they may
have been readable by someone other than your operators, take the steps that
follow this paragraph. The `live` image's
PDF export also draws emoji typed or picked in the editor, prints an unknown
emoji name as `:name:`, and keeps a link clickable only for `http`, `https`,
`mailto` and `tel` addresses, printing any other link, a relative one
included, as plain text. In the `web`, `space` and `live` images the editor's
Markdown serializer writes an unknown emoji name only when it is a plain
shortcode. In the `web` and `space` images the full-screen image viewer keeps
keyboard focus, closes on Escape and zooms with `+`, `=`, `-` and `0` without
those keys reaching the editor, and the callout emoji search keeps focus. The
`api`, `admin` and `proxy` code is unchanged since 0.7.0-rc.1.
Compared with 0.6.0, the release also carries everything the 0.7.0-rc.1
paragraph below describes.
From a release older than 0.6.0, including 0.6.0-rc.2, read the 0.6.0
paragraph below first. Rolling back to 0.6.0 needs no schema change and no
change to the values; [Release identity](#release-identity) lists what it
brings back.

If the `live` pods' earlier logs may have been exposed:

- Consider ending every session. Sessions are kept in the database, so
  deleting them signs every user out of the web app, Spaces and God Mode, and
  they sign in again. Run Django's shell in an API pod:

  ```bash
  kubectl --namespace "$NAMESPACE" exec deployment/"$RELEASE_NAME"-hangar-api -- \
    python manage.py shell -c "from plane.db.models import Session; Session.objects.all().delete()"
  ```

- Ending sessions does not revoke API tokens. Hangar itself sends none to the
  live server; if your own integrations sent an `x-api-key` or
  `Authorization` header to it, rotate those tokens too.
- Consider changing `LIVE_SERVER_SECRET_KEY`. It is in the Secret named by
  `existingSecrets.live.name` (`hangar-live` by default), and only the `live`
  Deployment and the general `worker` Deployment read it; the `api`
  Deployment does not carry it. Change it in that Secret, then restart both:

  ```bash
  kubectl --namespace "$NAMESPACE" rollout restart \
    deployment/"$RELEASE_NAME"-hangar-live deployment/"$RELEASE_NAME"-hangar-worker
  kubectl --namespace "$NAMESPACE" rollout status deployment/"$RELEASE_NAME"-hangar-live --timeout=5m
  kubectl --namespace "$NAMESPACE" rollout status deployment/"$RELEASE_NAME"-hangar-worker --timeout=5m
  ```

  Until both have restarted, the worker's document conversions are refused by
  the live server. If you set `fullnameOverride` or `nameOverride`, use the
  Deployment names they produce instead of `"$RELEASE_NAME"-hangar-…`.

Release 0.7.0-rc.1 adds no database or license migration compared with 0.6.0
and changes nothing in the chart's templates, values or Secrets. Upgrade from
0.6.0 with `helm upgrade` and `--version 0.7.0-rc.1`; Helm does not select a
release candidate otherwise. No other action is required, but read the link
change below first. Every release rebuilds all its images, so every image
digest changes. Of the application code, the `web` and `space` images move the
editor's toolbar, menus, popovers, tables, image controls, code block and
callout colour picker to the upstream Plane 1.5.0 components, stop writing
inline handler attributes on link hover, and close the emoji suggestions on
Escape without an error. In the `web`, `space` and `live` images, editor links
accept only `http`, `https`, `mailto` and `tel` addresses: no migration
rewrites stored content, but an existing link with another scheme, such as
`ftp:` or a bare `host:port`, loses its link and keeps its text when its
content is next converted. The `live` image refuses PDF export requests whose
workspace slug, page id or project id could change an API path, prints emoji,
callout emoji and mentions in the PDF from a bundled Noto Emoji font (about
2 MB more image), resolves mentions from the workspace member list, and no
longer logs an unhandled rejection or a "still in memory" error when a page
too large to save is closed. The `api` image lets a new work item comment take
a pasted or dropped image, held on the work item until the comment is saved,
and binds comment images only for their uploader, to a comment the uploader
may edit on the same work item, in the app and on published boards. Every
upload path now follows the work item's visibility, and a published board
serves only the images it shows, so some older images may no longer load on a
board, though they still load in the app; its
visual test seed command still refuses to run unless
`HANGAR_VISUAL_FIXTURES=1` is set, and no installation step uses it. The
`admin` and `proxy` code is unchanged.
From a release older than 0.6.0, including 0.6.0-rc.2, read the 0.6.0
paragraph below first. Rolling back to 0.6.0 needs no schema change and no
change to the values; [Release identity](#release-identity) lists what it
brings back.

Release 0.6.0 adds no database or license migration compared with 0.5.0 and
changes nothing in the chart's templates, values or Secrets. Upgrade from 0.5.0
with `helm upgrade` and `--version 0.6.0`. No other action is required. Every
release rebuilds all its images, so every image digest changes. Compared with
0.5.0, the `web`, `space`, `live` and `api` images carry what the 0.6.0-rc.2
paragraph below describes: the rest of the web app moves to the upstream Plane
1.5.0 design and no longer loads the 1.4 component libraries, the workspace
active cycles upsell page is removed, the editor's Markdown serializer writes a
callout's logo only when it is a single emoji or a plain icon name, the `live`
image build fails if the built server imports anything its production install
cannot resolve, and the visual test seed command in the `api` image refuses to
run unless `HANGAR_VISUAL_FIXTURES=1` is set. The `admin` and `proxy` code is
unchanged. From a release older than 0.5.0, including 0.5.0-rc.1, read the
0.5.0 paragraph below first. Rolling back to 0.5.0 needs no schema change and
no change to the values; [Release identity](#release-identity) lists what it
brings back.

Release 0.6.0-rc.2 adds no database or license migration compared with 0.5.0
and changes nothing in the chart's templates, values or Secrets. Upgrade from
0.5.0 with `helm upgrade` and `--version 0.6.0-rc.2`; Helm does not select a
release candidate otherwise. No other action is required. Every release
rebuilds all its images, so every image digest changes. Of the application
code, the `web` image carries the changes: a user's profile, the notifications
inbox, the home page, Hangar's capacity, work item type, workshop and Todoist
import screens, the maintenance bar and the remaining screens move to the
upstream Plane 1.5.0 design, and the web app no longer loads the 1.4 component
libraries; the editor's callout logo picker opens; profile activity says what a
worklog entry did; sub-work items can be filtered by work item type; and the
workspace active cycles upsell page is removed. The `space` image changes only
in the editor's callout logo picker, and the `live` image only in which parts of
the editor it loads. In all three, the editor's Markdown serializer writes a
callout's logo only when it is a single emoji or a plain icon name. The `live`
image build now fails if the built server imports anything its production
install cannot resolve: the `0.6.0-rc.1` `live` image did not start for that
reason, which is why there is no `0.6.0-rc.1` chart. The
`api` image changes only in the visual test seed command, which now refuses
to run unless `HANGAR_VISUAL_FIXTURES=1` is set; no installation step uses it.
The `admin` and `proxy` code is unchanged. From a release older than 0.5.0,
including 0.5.0-rc.1, read the 0.5.0 paragraph below first. Rolling back to
0.5.0 needs no schema change and no change to the values.

Release 0.5.0 adds no database or license migration compared with 0.4.0 and
changes nothing in the chart's templates, values or Secrets. Upgrade from 0.4.0
with `helm upgrade` and `--version 0.5.0`. No other action is required. Every
release rebuilds all its images, so every image digest changes. Compared with
0.4.0, the `web` image carries the design move and fixes that the 0.5.0-rc.1
paragraph below describes, and hides worklog entries in the profile feeds and
the inbox from readers whose project role may not read worklogs. The `api`
image, which the Celery workers also run, now keeps worklog entries, which
carry the logged time, from project guests in the profile activity feed and
its CSV export, the public API's activity list and detail, and the
notifications to a work item's subscribers, in the app and by e-mail, including
notifications stored before the upgrade; it refuses to create an intake item
on a project without intake, which used to answer 500 and leave a stray work
item; and it no longer prints a `Server Error` line for every 404. **API
clients:** creating, updating and deleting intake items through `/api/v1/` is
now refused with 400 whenever the project's intake is turned off or missing;
before, only both together were refused. E-mails already queued when the new
workers start are sent without a new role check. The `admin` and `space` images
change only in the Hangar logo on light surfaces; the `live` and `proxy` code
is unchanged. From a release older than 0.4.0, including a 0.4.0 release
candidate, read the 0.4.0 paragraph below first. Rolling back to 0.4.0 needs no
schema change and no change to the values, and brings those faults back.

Release 0.5.0-rc.1 adds no database or license migration compared with 0.4.0
and changes nothing in the chart's templates, values or Secrets. Upgrade from
0.4.0 with `helm upgrade` and `--version 0.5.0-rc.1`; Helm does not select a
release candidate otherwise. No other action is required. Every release
rebuilds all its images, so every image digest changes. Of the application
code, the `web` image carries the changes: its work items and their layouts,
filters and create dialog, views, drafts, pages, stickies, cycles, modules,
analytics and intake, and Hangar's own settings pages move to the upstream
Plane 1.5.0 design; "No estimate" now clears an estimate; the create dialog
shows a work item type's custom properties again; and the "Upgrade" button on
the active cycles page, which linked off the instance regardless of the
external links switch, is removed. Guests still see no worklogs. The `api`
image no longer prints a `Server Error` line for every 404, and the `admin`
and `space` images change only in the Hangar logo on light surfaces. The
`live` and `proxy` code is unchanged. From a release older than 0.4.0,
including a 0.4.0 release candidate, read the 0.4.0 paragraph below first.
Rolling back to 0.4.0 needs no schema change and no change to the values.

Release 0.4.0 adds one license migration, `0025`, compared with 0.3.0, and no
database migration, and changes nothing in the chart's templates, values or
Secrets. Upgrade from 0.3.0 with `helm upgrade` and `--version 0.4.0`; the
chart's migration Job runs `0025` with the others, and it needs no step of its
own. The migration changes no table: it adds the `ALLOW_MEMBERS_TO_INVITE` row
to the instance configuration with the value `0`. Every release rebuilds all
its images, so every image digest changes; compared with 0.3.0, the `api`,
`web`, `space` and `admin` images carry code changes, which the 0.4.0-rc.1 to
0.4.0-rc.4 paragraphs below describe one candidate at a time. In short: the
public board API no longer names project members, a breaking change for its
clients outside Hangar's own Spaces; the published boards and the web app's
shell, sign-in and onboarding, projects and settings move to the upstream Plane
1.5.0 design; page version history is recorded from the upgrade on; workspace
invitations become an admin's act until an operator turns on **God Mode →
Workspaces → Members can invite to workspaces**, which is off after the
upgrade; setting a first password is rate limited; and the Celery workers no
longer write task arguments, which held password-reset tokens, sign-in and
e-mail-change codes and invitation join tokens, to their log. **Logs written
before the upgrade are not rewritten**: after the upgrade, restrict who can
read the worker pods' logs and every copy your cluster's log collection holds,
and consider password-reset links and sign-in codes
issued while someone other than their user could read those logs as exposed.
The installer changes in this release, which make an outdated `setup.sh`
refuse to upgrade, concern Docker Compose and Swarm; nothing changes on
Kubernetes. Rolling back to 0.3.0 needs no schema change and no change to the
values: the configuration row stays and 0.3.0 does not read it. Rolling back
brings all those faults back and stops recording page versions.

Release 0.4.0-rc.4 adds no database or license migration compared with
0.4.0-rc.3 and changes nothing in the chart's templates, values or Secrets.
Compared with 0.3.0, 0.4.0-rc.1 and 0.4.0-rc.2 it carries license migration
`0025` from 0.4.0-rc.3, which the chart's migration Job runs with the others.
Upgrade from 0.3.0 or 0.4.0-rc.3 with `helm upgrade` and
`--version 0.4.0-rc.4`; Helm does not select a release candidate otherwise.
Every release rebuilds all its images, so every image digest changes; of the
application code, only the `api` image changes compared with 0.4.0-rc.3, and
the `web` image changes only in its in-app release notes. The `api` image also
runs the worker and beat-worker Deployments, the mail-worker and
import-worker Deployments where they are enabled, and the migration Job. Its Celery workers no longer write task arguments to their
log: up to and including 0.4.0-rc.3, and in upstream Plane, the workers'
`INFO` log carried password-reset tokens, sign-in and e-mail-change codes and
invitation join tokens, and now shows `[redacted]` in their place. **Logs
written before the upgrade are not rewritten**: after the upgrade, restrict who
can read the worker pods' logs and every copy your cluster's log collection
holds, and consider password-reset links and sign-in
codes issued while someone other than their user could read those logs as
exposed; they expire on their own, and a user can request a new one. The `api`
image also keeps the sender on a workspace invitation after its e-mail is sent,
so a member with **Members can invite to workspaces** on sees and manages the
invitations they send. Invitations sent before the upgrade have no recorded
sender and stay with workspace admins. Rolling back to 0.3.0 needs no schema
change and no change to the values, and brings both faults back.

Release 0.4.0-rc.3 adds one license migration, `0025`, compared with 0.3.0
and 0.4.0-rc.2, and changes nothing in the chart's templates, values or
Secrets. The migration changes no table: it adds the `ALLOW_MEMBERS_TO_INVITE`
row to the instance configuration with the value `0` and never overwrites a
row that is already there. It runs in the chart's migration Job with the
others and needs no step of its own. Upgrade from 0.3.0 or 0.4.0-rc.2 with
`helm upgrade` and `--version 0.4.0-rc.3`; Helm does not select a release
candidate otherwise. Compared with 0.4.0-rc.2, three images carry code changes
(every image is rebuilt with a new digest in each release). The `api`
image makes workspace invitations an admin's act: after the upgrade, workspace
members can no longer invite people, change or withdraw pending invitations,
or see the pending-invitation list, until an operator turns on **God Mode →
Workspaces → Members can invite to workspaces**; even then a member sees and
manages only the invitations they sent. Workspace admins are unaffected, and
invitations already pending stay valid. The `api` image also rate limits
setting a first password, per account and per client address. The `admin`
image adds that switch. The `web` image moves its shell, sign-in and
onboarding, projects, and workspace, project and account settings to the
upstream Plane 1.5.0 components, keeps a new API token's secret out of its
cached token list, and offers the invitation controls only where the server
accepts them. The `space` and `live` application code is unchanged. The
installer changes in this candidate, which name the requested release in the
upgrade output, concern Docker Compose and Swarm; nothing changes on
Kubernetes. Rolling back to 0.3.0 needs no schema change and no change to the
values: the configuration row stays and 0.3.0 does not read it. Rolling back
gives workspace members their previous invitation rights again.

Release 0.4.0-rc.2 adds no database or license migration compared with 0.3.0
or 0.4.0-rc.1 and changes nothing in the chart's templates, values or Secrets.
Upgrade from 0.3.0 or 0.4.0-rc.1 with `helm upgrade` and
`--version 0.4.0-rc.2`; Helm does not select a release candidate otherwise. No
other action is required. Compared with 0.4.0-rc.1, three images change. The
`api` image records page version history, which no earlier Hangar release
did; versions are recorded from this release on, not for earlier edits. Its
public board API now returns a work item's votes and reactions from the
`issues/<issue>/votes/` and `issues/<issue>/reactions/` lists, which always
answered an empty list, still scoped to the board and reduced to the public
actor, and answers an empty `vote_items` and `reaction_items` instead of
`null`. The `space` image saves the first reaction on a work item, which it
used to drop. The `web` image loads the upstream Plane 1.5.0 design tokens, so
colours, font weights, line heights and letter-spacing shift slightly across
the web app while its components stay the same; it now waits for its
translations before it hydrates. The `admin` and `live` application code is
unchanged. The installer change in this candidate, which prints the command
that starts the services after an upgrade, concerns Docker Compose; nothing
changes on Kubernetes. Rolling back to 0.3.0 needs no schema change and no
change to the values; page versions recorded on this release stay in the
database and stay readable, but 0.3.0 records no new ones.

Release 0.4.0-rc.1 adds no database or license migration compared with 0.3.0
and changes nothing in the chart's templates, values or Secrets. Upgrade from
0.3.0 with `helm upgrade` and `--version 0.4.0-rc.1`; Helm does not select a
release candidate otherwise. No other action is required. Two images change.
The `space` image, which serves the published boards, moves to the upstream
Plane 1.5.0 design on the Propel component library with its per-request nonce
Content-Security-Policy unchanged; its emoji picker reads its data from the
instance, never from a CDN, and the boards still show only the key, state,
priority, labels and due date. The `api` image's public board API
(`/api/public/`) no longer names project members: work items lose
`assignee_ids` and `created_by`, `anchor/<anchor>/members/` answers 404,
commenters, voters and reactors are reduced to `id`, `display_name`,
`avatar_url` and `is_bot`, and grouping by a person answers 400 while person
filters are ignored. That is a breaking change for any client of that API
outside Hangar's own Spaces. The `web`, `admin` and `live` application code is
unchanged. The installer change in this release, which makes an outdated
`setup.sh` refuse to upgrade, concerns Docker Compose and Swarm; nothing
changes on Kubernetes. Rolling back to 0.3.0 needs no schema change and no
change to the values, and brings back the previous board design and member
data.

Release 0.3.0 adds no database or license migration compared with 0.2.2 and
changes nothing in the chart's templates, values or Secrets; upgrade from 0.2.2
with `helm upgrade` and `--version 0.3.0` and no other action. Only God Mode,
served by the `admin` image, changes visibly: it moves to the upstream Plane
1.5.0 design on the Propel component library, with its secrets still
write-only, its secret fields no longer filled with a browser's saved password,
and its Content-Security-Policy unchanged. The `web` and `space` images are
rebuilt with Tailwind 4.2.4 without a visible change; the `api` and `live`
application code is unchanged. The installer fix in this release, which keeps
`plane.env` and its copies readable by the owner only, concerns Docker Compose
and Swarm; on Kubernetes the secrets are Kubernetes Secrets and nothing
changes. Rolling back to 0.2.2 needs no schema change and no change to the
values, and brings back the previous God Mode design. The release was tested
on a Docker Compose installation; Kubernetes was not installed on a cluster,
so the chart stays qualified for evaluation on AMD64 only.

Release 0.3.0-rc.2 adds no database or license migration compared with 0.2.2
or 0.3.0-rc.1 and changes nothing in the chart's templates, values or Secrets.
Upgrade from 0.2.2 or 0.3.0-rc.1 with `helm upgrade` and
`--version 0.3.0-rc.2`; Helm does not select a release candidate otherwise. No
other action is required. Only God Mode, served by the `admin` image, changes
visibly: it moves to the upstream Plane 1.5.0 design on the Propel component library, with
its secrets still write-only and its Content-Security-Policy unchanged, and
this candidate fixes its toasts, dialog close buttons and repeat-load hydration
error found in `0.3.0-rc.1`. The `web` and `space` images are rebuilt with
Tailwind 4.2.4 without a visible change; the `api` and `live` application code
is unchanged. The installer fix in this release, which keeps `plane.env` and
its copies readable by the owner only, concerns Docker Compose and Swarm; on
Kubernetes the secrets are Kubernetes Secrets and nothing changes. Rolling back
to 0.2.2 needs no schema change and no change to the values, and brings back
the previous God Mode design.

Release 0.2.2 adds no database or license migration compared with 0.2.1 and
changes nothing in the chart's templates, values or Secrets; upgrade from
0.2.1, 0.2.0 or 0.1.4 with `helm upgrade` and `--version 0.2.2` and no other
action. Only its `api` image changes: when God Mode clone detection fires
because a security key's signature counter goes backwards, Hangar now ends
every application and console session of that administrator instead of only
disabling the key, and the counter is checked under a row lock so that a copy
used at the same moment as the real key is caught. The event is now logged to
`plane.security` instead of `plane.exception`. An upgrade from 0.2.0 or 0.1.4
also brings everything 0.2.1 and 0.2.0 changed, described below. Rolling back
to 0.2.1 needs no schema change and no change to the values, but brings back
the session that survives clone detection and the race.

Release 0.2.1 adds no database or license migration compared with 0.2.0 and
changes nothing in the chart's templates, values or Secrets; upgrade from
0.2.0 or 0.1.4 with `helm upgrade` and `--version 0.2.1` and no other action. Its
`api` image moves to mistune 3.3.4, which fixes two quadratic-time denials of
service in Markdown parsing (GHSA-phmp-hrw4-r36r and GHSA-ww7q-mxrj-5ffg) that
let a signed-in user tie up an API worker's CPU. The God Mode `5198` reset hint
now names the administrator's address. The other changes concern only the
all-in-one image, which Kubernetes does not use. An upgrade from 0.1.4 also
brings everything 0.2.0 changed, described below. Rolling back to 0.2.0 needs
no schema change and no change to the values, but brings the mistune denial of
service back.

Release 0.2.0 adds no database or license migration compared with 0.1.4 and
changes nothing in the chart's values or Secrets. Its only template change is the object-storage
origins of the frontends' Content-Security-Policy described in
[Content-Security-Policy](#content-security-policy): a production install with
`pathStyle: false` now allows the endpoint origin the API signs, so browser
uploads and stored images load. Upgrade from 0.1.4 with `helm upgrade` and
`--version 0.2.0`; no other action is required. The `live` image moves to
Tiptap 3 and Hocuspocus 3.4, which also repairs real-time collaboration: on
0.1.3 and 0.1.4 the live server could not load or store a page, so concurrent
edits by two people were lost and pages were saved only by the browser's
fallback. Stored page documents do not change, and browser tabs opened before
the upgrade keep syncing, but should be reloaded. During the rolling update the
old and new `live` pods share Valkey for a short time; their channels and
message format are the same, but that mix is not tested upstream, so a page
edited in that window may need a reload. The `api` image is now built from a
hash-locked uv environment and contains no `pip`; it removes PostHog support, so
`POSTHOG_API_KEY` and `POSTHOG_HOST` are ignored. Rolling back to 0.1.4 needs no
schema change and no change to the values, but brings back the collaboration
bug and the blocked production uploads; if you roll back, ask users not to edit
the same page at the same time.

Release 0.1.4 adds no migrations and changes nothing in the chart's Secrets.
It adds one optional value, `application.numProxies`, rendered as `NUM_PROXIES`
in the API ConfigMap; its default, `null`, keeps the previous behaviour, so an
upgrade from 0.1.3 with `helm upgrade` needs no other action. Set it as
[Client IP and rate limiting](#client-ip-and-rate-limiting) describes once you
know how many proxies sit in front of the API. The release also stops accounts
bound to an identity provider from obtaining a local password; run
`python manage.py audit_user_identities --federated-with-password` in an API pod
after the upgrade to find passwords such accounts obtained earlier. Rolling back
to 0.1.3 needs no schema change, but remove `application.numProxies` from the
values first, because the 0.1.3 schema does not accept it, and the rollback
reopens those password paths.

Release 0.1.3 adds one migration, `db.0136`, which builds an index on intake
snooze times concurrently, without locking the table, and changes nothing in the
chart, its values or its Secrets; upgrade from 0.1.2 with `helm upgrade` and no
other action. It backports the upstream Plane 1.5.0 access-control fixes Hangar
did not yet carry, among them a page access check on every live collaboration
connection, so the `live` and `api` images must come from the same release, which
the chart already guarantees. Rolling back to 0.1.2 needs no schema change but
reopens those issues.

Release 0.1.2 adds no migrations and changes nothing in the chart, its values or
its Secrets; upgrade from 0.1.1 with `helm upgrade` and no other action. It
backports two upstream Plane authorization fixes: project members no longer read
or change each other's personal member settings (GHSA-gx67-r6wp-3357), and
project guests limited to their own work items can no longer download or copy
the files of other work items by asset ID (GHSA-wq96-4xjj-j4qg). Rolling back to
0.1.1 needs no schema change but reopens both.

Release 0.1.1 adds no migrations and changes nothing in the chart, its values or
its Secrets; upgrade from 0.1.0 with `helm upgrade` and no other action. Its
images are rebuilt with current Alpine packages, which fixes the `libpq`
findings the nightly scan reported in the 0.1.0 `api` image. The API now refuses
to start with an empty or published template `SECRET_KEY`, and Live with an
empty or template `LIVE_SERVER_SECRET_KEY`; the chart reads both from the
operator's Secret, so a deployment that followed the configuration reference is
unaffected. Each release also publishes a signed `SHA256SUMS`, a
`release-manifest.json` naming every image digest, and one SPDX SBOM per image,
alongside the chart. Rolling back to 0.1.0 needs no schema change.

Release 0.1.0 adds no migrations and changes nothing in the chart. It carries the
application code of rc.72 and is the first release published as stable rather
than as a pre-release, so the images gain a `stable` tag. Kubernetes support is
unchanged: the chart remains qualified for evaluation only. The Compose and
Swarm installers now prefer the newest stable release over later release
candidates; neither concerns the chart.

Release rc.72 also added no migrations and changed nothing in the chart. It removed
the placeholder origin, `https://hangar.example.com`, that the `web`, `admin`
and `space` images carried compiled in: the frontends now call the origin the
page was opened from unless the runtime `config.js` names one. The chart has
always set the origin through `config.js`, so Helm installs behave as before;
the change repairs Compose, Swarm and all-in-one installs, whose installers also
find and download the release again. A rollback to rc.71 brings the placeholder
back, which the chart overrides as before. The `beat-worker` pod now stops on
SIGTERM: its start script ran `celery beat` as a child that never received the
signal, so every rollout or drain waited the full termination grace period and
ended in SIGKILL.

Release rc.71 also added no migrations and changed nothing in the chart. Its images
carry current Alpine packages, which fixes `libxslt` (CVE-2026-87636,
CVE-2026-9947) in the `web`, `admin` and `api` images and `krb5-libs` in the
`api` image: release builds now upgrade the Alpine packages afresh instead of
reusing that step from the build cache. The `live` image moves to `effect`
3.22.4 and `@effect/platform` 0.97 (GHSA-chp3-j5qr-2vfr), whose affected cookie
helpers Hangar does not call. The other change, idling the bundled object
storage when `USE_MINIO=0`, concerns Compose and Swarm installs only.

Release rc.70 also added no migrations and changed nothing in the chart. It fixed the
profile overview ("Your work"), which failed to render for anyone assigned a
work item without a state; the user stats and the user's workspace dashboard summary no longer
return a `state_distribution` row whose group is null. The `proxy` image's
Caddy was rebuilt with `golang.org/x/net` 0.62.0, past CVE-2026-78661.

An upgrade from rc.68 or earlier also takes in rc.69, which adds migration `db.0135_remove_apitoken_is_service_and_allowed_rate_limit`,
which drops two unused API token columns and rewrites no rows; the release Job
applies it as usual. rc.68 loads both columns whenever it authenticates an API
key, and the migration Job runs alongside the rollout, so rc.68 pods still
serving once it has applied refuse API-key requests until they are replaced;
sessions are not affected. To roll back to rc.68, first run
`python manage.py migrate db 0134_reset_project_deploy_board_identity` in an
rc.69 API pod, then roll the release back. The reversal recreates both columns
with their former defaults. Between the two steps creating an API token fails on
rc.69, and an rc.69 pod that restarts waits for migrations, so keep that window
short. The `v1` state endpoints now refuse writes from project members who are
not admins, so an integration that manages states needs a project admin's token.
The object-storage credential change in rc.69 concerns the Compose and Swarm
bundles only; the chart already takes those credentials from the
`existingSecrets.objectStorage` Secret, and nothing in the chart changes.

An upgrade from rc.67 or earlier also takes in rc.68, which adds no migrations. It repairs `ext.0037`, shipped in rc.64, which
failed the release Job on every database holding a Workshop with
`AttributeError: type object 'Issue' has no attribute 'objects'`; the migration
is atomic, so such a deployment is still at `ext.0036` and the release Job
applies the rest.

An upgrade from rc.66 or earlier also takes in rc.67, which adds no migrations
either. The `space` and `live` images now carry
runtime dependencies only, and the instance-admin console's workspace create
refuses a `logo_asset`.

An upgrade from rc.65 or earlier also takes in rc.66, which adds no migrations
either. It tightens who may change assets: only a
project admin or a workspace admin changes a project's cover, changing a
project's attachments needs membership of that project (for a workspace admin
too), and a project or workspace accepts only its own cover or logo in
`cover_image_asset` or `logo_asset`. Nothing in the chart changes.

An upgrade from rc.64 or earlier also takes in rc.65, whose three changes can stop
a running deployment from working as before, so check them before upgrading:

- **A `rediss://` Valkey must present a certificate the API trusts.** Connections
  now verify the certificate and hostname. The chart cannot mount a CA bundle, so
  for a self-signed or private-CA Valkey add `ssl_cert_reqs=none` to the URL in the
  cache Secret, which turns certificate verification off again as a temporary
  measure ([production install](production-install.md)).
- **Cookie-authenticated writes must come from the instance's own origins.** A
  browser on another origin gets 403, and so does a client whose origin is missing
  from the base URLs.
- **`/api/instances/` answers only the sign-in configuration without a console
  session.** A monitor or script that read the version from it must sign in and
  read `/api/users/me/instance-config/`, or use the image's version label.

rc.65 also adds migration `0134` in the `db` application, which re-points any
project deploy board that names another project at its own, soft-deleting (and so
unpublishing) the extra board where the project already has one.

The evaluation profile's SeaweedFS rolls once on an upgrade from rc.64 or earlier (see
[Evaluation object storage](#evaluation-object-storage)).

Before upgrading, check that `hangar.publicOrigin` and the base URLs are the
origins users actually open. The Content-Security-Policy is enforced from this
release, and Chrome checks `form-action` on the redirect the API answers sign-in
with -- if those origins are wrong, the form is refused and sign-in silently does
nothing.

Basic calendar access continues to consume free/busy ranges. Optional invitation
recognition requires `calendar.events.readonly`, a separate trainer consent, and
workspace administrator rules configured in Team capacity. It reads times and
participation without requesting event titles or descriptions. Optional
materialization (`googleCalendarCapacity.materialization.enabled`, off by
default, and inert unless `googleCalendarCapacity.enabled` is also set)
additionally reads the title of events that already match a rule, for the
training report and the calendar import; the availability path is unchanged and
still requests none. Leaving it off does not hide those two screens — they are
reachable and empty, and every trainer is reported as never synced.

Recognition reads each trainer's own calendar for identity, under a mask that
requests no titles, because a shared calendar that hides its guest list gives the
API no attendees to match. Optional write-back
(`ENABLE_GOOGLE_CALENDAR_WRITEBACK`, off by default) additionally creates events
on the rule's calendar through an account a coordinator connects per rule.
Missing access or unverified configured calendars block new bookings. See the
[configuration reference](configuration.md#google-calendar-trainer-capacity) and
[planner setup](../capacity-planner.md) before enabling those rules.

## Support boundary

The evaluation profile passed an ephemeral-cluster exercise covering Restricted
Pod Security, migrations, HTTPS ingress, WebSockets, positive and negative
network-policy checks, dependency connectivity, object-storage persistence, an
atomic upgrade, rollback-on-failure behavior, uninstall, and retained PVCs.

The release workflow verifies anonymous access to the 0.1.0 chart archive, OCI
chart and digest-pinned images, and creates provenance attestations and keyless
Cosign signatures. No new live-cluster qualification is claimed for 0.1.0.

Production support remains blocked on production-profile installation and
application-flow testing, coordinated backup and restore, migration-failure
recovery, vulnerability and license review, and a completed support matrix. See
the [qualification checklist](../kubernetes-deployment-plan.md#release-qualification-checklist)
for the authoritative gate status.
