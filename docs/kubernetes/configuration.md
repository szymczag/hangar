# Kubernetes configuration reference

This reference describes the operator-facing values of the Hangar Helm chart.
The authoritative machine-readable constraints are in
[`values.schema.json`](../../charts/hangar/values.schema.json), and the complete
defaults are in [`values.yaml`](../../charts/hangar/values.yaml).

## Profiles

`deploymentProfile` accepts exactly `production` or `evaluation`.

| Setting                                      | Production      | Evaluation                   |
| -------------------------------------------- | --------------- | ---------------------------- |
| `deploymentProfile`                          | `production`    | `evaluation`                 |
| `evaluation.enabled`                         | `false`         | `true`                       |
| PostgreSQL, Valkey, RabbitMQ, object storage | External        | Bundled and single replica   |
| `publicUrl.scheme`                           | Must be `https` | `https` strongly recommended |
| Object-storage endpoint                      | Must use HTTPS  | Set internally by the chart  |

The profile and `evaluation.enabled` must agree. Schema validation rejects mixed
configurations.

## Top-level value groups

| Value group                               | Purpose                                                                                                 |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `global`                                  | Shared image-pull Secrets, Pod labels, and Pod annotations                                              |
| `publicUrl`                               | Canonical external scheme and host                                                                      |
| `application`                             | Allowed hosts, upload limits, signed URLs, retention, API rate limits, and webhook destination controls |
| `existingSecrets`                         | Names and keys of pre-existing Secret resources                                                         |
| `mail`                                    | SES API delivery, feedback, OpenPGP, receipt retention, and dedicated mail-worker settings              |
| `googleCalendarCapacity`                  | Read-only Google Calendar capacity and optional training invitation recognition                         |
| `externalServices`                        | Non-secret external object-storage settings                                                             |
| `observability`                           | Optional OTLP endpoint and metrics protocol                                                             |
| `ingress`                                 | Controller class, annotations, and TLS Secret                                                           |
| `gateway`                                 | Gateway API creation/attachment, listener, class, and TLS Secret                                        |
| `networkPolicy`                           | Ingress-controller/DNS selectors and private egress exceptions                                          |
| `podDefaults`                             | Scheduling and termination defaults shared by application Pods                                          |
| `web`, `admin`, `space`, `live`, `api`    | Images, replicas, resources, and PDBs for application services                                          |
| `worker`, `externalWorker`, `beatWorker`  | Worker replicas, resources, and PDBs                                                                    |
| `migrator`                                | Migration timeouts, retries, retention, and resources                                                   |
| `evaluation-*`, `evaluationObjectStorage` | Bundled dependency settings for evaluation only                                                         |

## Public URL and routing

```yaml
publicUrl:
  scheme: https
  host: hangar.example.com

ingress:
  enabled: true
  className: nginx
  annotations: {}
  tls:
    secretName: hangar-tls
```

`publicUrl` is canonical: it configures Django and Live, the frontend runtime
`config.js`, and all five Vite URL fallbacks. Ingress mode terminates TLS using
`ingress.tls.secretName`. The chart is controller-neutral and does not impose
request-size or WebSocket annotations.

The Ingress routes:

| Path                       | Backend component       |
| -------------------------- | ----------------------- |
| `/api`, `/auth`, `/static` | API                     |
| `/live`                    | Live/WebSocket service  |
| `/god-mode`                | Administration frontend |
| `/spaces`                  | Spaces frontend         |
| `/`                        | Web frontend            |

The most specific paths precede `/`. Preserve this ordering if extending the
chart.

For Gateway API/Envoy, use `charts/hangar/examples/gateway-values.yaml`.
`gateway.enabled: true` suppresses the Ingress. With `gateway.create: true`, the
chart creates an HTTPS listener that terminates TLS; otherwise `name`, optional
`namespace`, and `sectionName` attach routes to an existing listener. Exact
`/god-mode`, `/spaces`, `/live`, and `/api` requests are normalized with 308
redirects, and the API route overwrites forwarded scheme, host, and port headers
with the canonical HTTPS origin.

## Application policy

| Value                                  | Default      | Constraint or effect                                       |
| -------------------------------------- | ------------ | ---------------------------------------------------------- |
| `application.allowedHosts`             | `[]`         | Additional hostnames; the public host is always configured |
| `application.fileSizeLimit`            | `5242880`    | Bytes, from 1 through 1 GiB                                |
| `application.signedUrlExpiration`      | `3600`       | Seconds, from 60 through 86400                             |
| `application.hardDeleteAfterDays`      | `60`         | Days, from 1 through 3650                                  |
| `application.apiKeyRateLimit`          | `60/minute`  | Count from 1 to 999999 per second, minute, hour, or day    |
| `application.anonRateLimit`            | `30/minute`  | Requests without a session per client address; see below   |
| `application.instanceRateLimit`        | `300/minute` | Page load reads per client address; see below              |
| `application.numProxies`               | `null`       | Proxy hops in front of the API, 0 through 10; see below    |
| `application.issueExportRateLimit`     | `10/hour`    | Work item exports each user may start; see below           |
| `application.unboundImageSweep`        | `dry-run`    | `"off"`, `dry-run` or `"on"`; see below                    |
| `application.webhookAllowedHosts`      | `[]`         | Explicit outbound webhook hostname allowlist               |
| `application.webhookAllowedCIDRs`      | `[]`         | Explicit outbound webhook network allowlist                |
| `application.webhookDisallowedDomains` | `[]`         | Explicit domain denylist                                   |

Coordinate the ingress controller's request-body limit with
`application.fileSizeLimit`. The lower limit wins.

Live accepts collaboration WebSocket frames of at most 10 MiB, twice the default
`application.fileSizeLimit`. Live does not read this value, so raising it above
10 MiB does not raise that ceiling; a single page edit larger than 10 MiB closes
the editor's socket.

### Unbound-image sweep and work item export rate

`application.unboundImageSweep` renders as `UNBOUND_IMAGE_SWEEP` and
`application.issueExportRateLimit` as `ISSUE_EXPORT_RATE_LIMIT` in the API
ConfigMap. The API, every worker, the scheduler (`beat-worker`) and the
migrator read that ConfigMap, so all of them run with the same values; no
workload sets either variable on its own.

The chart has no value for `ISSUE_COPY_RATE_LIMIT`, which from `0.9.18-rc.1` limits how often
one person can copy a work item together with its sub-work items. The default, `30/hour`,
applies. It cannot be changed through the chart in this release.

Every day at 04:30 UTC the scheduler starts the unbound-image sweep. It looks
at description images uploaded more than 30 days ago that are bound to no work
item, draft, comment or page, and keeps every one that any stored text of its
workspace still embeds. `application.unboundImageSweep` decides what it does
with the others:

| Value               | Behaviour                                                                                                                         |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `"off"`             | The task does nothing.                                                                                                            |
| `dry-run` (default) | Deletes nothing; only logs each image it would delete (`assets:unbound-sweep-candidate`: id, object key, workspace, age in days). |
| `"on"`              | Deletes the record and the stored object, and logs each one (`assets:unbound-swept`: id and object key).                          |

Every run also logs a summary (`assets:unbound-sweep`). Review the dry-run
lines in the worker logs before you set `"on"`; deleted images are not
restored by switching back or by a rollback. Quote `"on"` and `"off"` in a
values file: unquoted, YAML reads them as the booleans `true` and `false`, and
the schema refuses the value. `--set application.unboundImageSweep=on` passes a
string and needs no quoting. The schema accepts only these three lower-case
strings; the API itself refuses any other value at startup, which stops the API,
the workers and the scheduler.

`application.issueExportRateLimit` limits how many work item exports each user
may start; a refused request spends none of the shared upload budget, and
reading an export is not limited. It uses DRF rate syntax: a count from 1 to
999999, a slash, and a period the API reads by its first letter, `s`, `m`, `h`
or `d`, such as `10/hour`, `10/h` or `100/day`. The schema refuses anything
else, including surrounding whitespace, so a value the chart renders is one the
API accepts at startup.

Every rate value of the chart (`application.apiKeyRateLimit`,
`application.anonRateLimit`, `application.instanceRateLimit`,
`application.issueExportRateLimit`, the `todoistImports` rates and
`googleCalendarCapacity.limits`) takes a count of at most 999999, and the API
refuses a larger count in any rate variable at startup. A larger count would
all but switch the limit off while the API keeps a timestamp per request for
each client in Valkey, so a limit is lifted by raising it within that bound, not
past it.

The chart puts both into the API ConfigMap, whose checksum is an annotation on
the API, Live, worker and scheduler Pods, so changing either value restarts
those Pods on `helm upgrade`. Chart `0.9.3` and earlier render neither variable,
so those installations run `dry-run` and `10/hour`; with unchanged values the
first upgrade to a chart that renders them adds the two keys with those same
values and changes nothing else, although the changed checksum restarts the
same Pods once.

### Client IP for rate limits

`application.anonRateLimit` (`ANON_RATE_LIMIT`) is one budget per client address
for API requests without a session. `application.instanceRateLimit`
(`INSTANCE_RATE_LIMIT`) is a separate one for `GET /api/instances/` and
`GET /api/maintenance/`, which page loads read. Both take the syntax of
`application.issueExportRateLimit`; empty or `null` means the API's default,
`30/minute` and `300/minute`. See
[Client IP and rate limiting](README.md#client-ip-and-rate-limiting).

Every per-address throttle of the API picks the client address from
`X-Forwarded-For`: the two limits above,
`AUTHENTICATION_RATE_LIMIT` on sign-in, sign-up, magic-link, password and email
change requests, and the God Mode second-factor limits. `application.numProxies`
renders as `NUM_PROXIES` and tells them how many trusted proxies appended to
that header. The chart cannot know the chain in front of the controller, so it
leaves the value unset and it must be set to match. The schema accepts `null` or
an integer from 0 to 10, and the API refuses anything else at startup:

- `null` (default) keeps the API default: the whole header is the client
  identity. Behind a controller or load balancer that appends to a
  client-supplied header (Envoy Gateway does by default), a client that varies
  the header it sends gets a fresh throttle bucket each time.
- `1` when clients reach the ingress controller or Gateway directly, or through
  a layer-4 load balancer that does not add HTTP headers. The API then uses the
  address the controller appended and ignores anything the client supplied.
- One more per HTTP load balancer or CDN in front of the controller that appends
  to `X-Forwarded-For`, for example `2` behind a cloud HTTP load balancer.
- `0` ignores the header and uses the connecting Pod address, which is the
  controller's for every request; avoid it unless the API is never behind a proxy.

Too high a value lets a client choose its throttle identity again; too low a
value throttles every user behind the same edge proxy together, so a few failed
sign-ins anywhere lock everyone out of signing in for the rest of the minute. The controller
must see the real client address: with a layer-4 load balancer, use
`externalTrafficPolicy: Local` or the PROXY protocol on the controller Service.
The same value decides the client address the API records: request logs, the
API activity log, session and last sign-in records and security key use. The
entry is chosen by its position counted from the right; unset, those record the
rightmost entry, the controller's view. The runner audit trail records the
connection's peer instead. A controller that appends keeps the entries the
client sent: only the rightmost entries, one per proxy that appends, come from
your infrastructure, and everything to their left is what the client sent. The
API Service is a ClusterIP Service: keep the API reachable only through the
controller. Per-address limits key an IPv6 client on its /64, so clients in one
/64 share a budget; IPv4 clients and recorded addresses keep the full address.
See
[cross-origin-and-client-address.md](../cross-origin-and-client-address.md#the-client-address).

The chart sets `CORS_ALLOWED_ORIGINS` for the API and the live server to the
`publicUrl` origin. Web, published boards, God Mode, live and the API share
that one origin, so the browser's requests are same-origin; the API never
allows every origin.

## Live PDF asset egress

| Value                       | Default | Constraint or effect                                                         |
| --------------------------- | ------- | ---------------------------------------------------------------------------- |
| `live.pdfAssetAllowedHosts` | `[]`    | Exact operator-trusted hostnames allowed to resolve to private address space |

PDF export validates all DNS answers and pins the socket to the address that was
checked. It repeats that process for every redirect, rejects non-HTTP(S)
destinations, caps image count/time/body size, and re-encodes accepted images
before rendering. An allowlisted hostname still uses DNS pinning, but its
resolved address is intentionally permitted to be private. Use this only when a
trusted S3-compatible service returns an internal hostname in presigned URLs.
Public storage origins and the chart's default public endpoint require no entry.

## Live shutdown

| Value                         | Default | Constraint or effect                                                     |
| ----------------------------- | ------- | ------------------------------------------------------------------------ |
| `live.shutdownTimeoutSeconds` | `50`    | 3 to 300; at least 2 s below `podDefaults.terminationGracePeriodSeconds` |

See [Live shutdown](README.md#live-shutdown) and the termination grace period
under `podDefaults` below.

## Secret interface

The chart stores only Secret names and key names in the Helm release.

| Value                           | Default resource        | Default key                                                  |
| ------------------------------- | ----------------------- | ------------------------------------------------------------ |
| `existingSecrets.application`   | `hangar-application`    | `SECRET_KEY`, `CALENDAR_TOKEN_ENCRYPTION_KEYS`               |
| `existingSecrets.live`          | `hangar-live`           | `LIVE_SERVER_SECRET_KEY` (Live, general and external worker) |
| `existingSecrets.database`      | `hangar-database`       | `DATABASE_URL`                                               |
| `existingSecrets.cache`         | `hangar-cache`          | `REDIS_URL`                                                  |
| `existingSecrets.queue`         | `hangar-queue`          | `AMQP_URL`                                                   |
| `existingSecrets.objectStorage` | `hangar-object-storage` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`                 |
| `existingSecrets.mail`          | `hangar-mail`           | Optional dedicated SES and SQS static credential keys        |

Evaluation adds dependency keys to the same resources:

| Secret            | Additional evaluation keys                                                            |
| ----------------- | ------------------------------------------------------------------------------------- |
| `hangar-database` | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `USERDB_USER`, `USERDB_PASSWORD` |
| `hangar-cache`    | `VALKEY_PASSWORD`, `users.acl`                                                        |
| `hangar-queue`    | `RABBITMQ_DEFAULT_USER`, `RABBITMQ_DEFAULT_PASS`, `ERLANG_COOKIE`                     |

Missing resources or keys appear as `CreateContainerConfigError`; Helm cannot
validate their contents without Secret-reading RBAC, which the chart does not
request.

## Google Calendar trainer capacity

The integration is opt-in and disabled by default:

```yaml
googleCalendarCapacity:
  enabled: true
  limits:
    userRate: 20/minute
    workspaceRate: 60/minute
  materialization:
    enabled: false
    windowPastDays: 90
    windowFutureDays: 180
    retiredRetentionDays: 30

existingSecrets:
  application:
    name: hangar-application
    secretKeyKey: SECRET_KEY
    calendarTokenEncryptionKeysKey: CALENDAR_TOKEN_ENCRYPTION_KEYS
```

Create a Google OAuth **Web application**, enable the Google Calendar API, and
register `https://<publicUrl.host>/auth/google/calendar/callback/` as an exact
redirect URI. Configure the existing Hangar `GOOGLE_CLIENT_ID` and
`GOOGLE_CLIENT_SECRET` instance settings. The consent screen must allow
`openid`, `email`, `calendar.calendarlist.readonly`, and
`calendar.events.freebusy`. For optional training invitation recognition, also
allow `calendar.events.readonly`; each trainer explicitly grants this additional
scope from My capacity. Administrators configure calendar + organizer rules in
Team capacity, not in Helm values or Git. The trainer must have Google access to
the configured shared calendar. See [planner setup](../capacity-planner.md).

`CALENDAR_TOKEN_ENCRYPTION_KEYS` is a comma-separated Fernet keyring. The first
key encrypts new refresh tokens and remaining keys are read fallbacks for
rotation. Keep it distinct from Django `SECRET_KEY`, back it up in the secret
manager, never place it in Helm values, and do not remove an old key until all
credentials, encrypted Google identities, calendar selections and training rules
have been re-encrypted. Rules record the key used for their encrypted identifiers.

Capacity requests query Google live and cache anonymous busy intervals in
Valkey for five minutes. Basic free/busy access reads no event details. Optional
training recognition reads times, organizer and attendee responses, and retains
only matched occurrence times, response status and an opaque identity in its cache.

`materialization` is a second switch on top of `enabled`, and does nothing
without it. It starts the background sweep that records recognized training so
the training report and the calendar import have something to read; with it off,
both surfaces are reachable and empty, and every trainer is reported as never
synced rather than as having run no training. Turn it on deliberately, because
the sweep reads the titles of events that match a rule, which plain capacity
never does — see the release notes for what is kept and who may read it.

`windowPastDays` and `windowFutureDays` are how far the sweep re-reads, snapped
outwards to whole months. They are not a retention policy: records outside the
window are left alone, because a report about last year is what they exist to
answer. They do bound what is collected, so training planned further ahead than
`windowFutureDays` is silently not picked up — set it past the horizon your
calendar is actually planned to. `retiredRetentionDays` is how long a record the
sweep marked gone is kept before deletion.
It requests no titles, descriptions, locations or conferencing data and exposes no
attendee lists in team capacity. Provider or credential failures produce unknown
availability rather than free time; new bookings require fresh availability from
all configured sources. Stale cached results are view-only for up to one hour.

Each request is limited to 25 explicitly selected trainers and a 14-day range.
The per-user and per-workspace limits are enforced atomically through Valkey;
requests fail closed with HTTP 503 if admission cannot be checked. Keep the
workspace limit at least as high as the user limit. Disconnect revokes the
Google token when the account has no other workspace connection and clears
cached access tokens and busy windows.

## Secure email delivery

`mail.enabled` activates the durable outbox, Amazon SES v2 API transport,
OpenPGP policy, feedback consumer, and a dedicated `mail-worker` Celery queue.
The production chart accepts `ses_api`; it intentionally does not open SMTP
port 587 or require a source-IP allowlist.

```yaml
mail:
  enabled: true
  provider: ses_api
  sender: "Hangar <hello@hangar.example.com>"
  replyTo: "support@example.com"
  messageIdDomain: hangar.example.com
  ses:
    region: eu-central-1
    accountId: "123456789012"
    authConfigurationSet: hangar-auth
    notificationConfigurationSet: hangar-notifications
    eventsQueueUrl: https://sqs.eu-central-1.amazonaws.com/123456789012/hangar-mail-events
    eventsTopicArn: arn:aws:sns:eu-central-1:123456789012:hangar-mail-events
  openpgp:
    enabled: true
  auditRetentionDays: 90
  serviceAccount:
    create: true
    annotations:
      eks.amazonaws.com/role-arn: arn:aws:iam::123456789012:role/hangar-mail-worker
```

OpenPGP ciphertext is created before a protected notification enters the
outbox, public certificates are stored as public material, and clear account
mail retains receipt metadata only. Workload identity supplies the mail
worker's SES/SQS permissions. Deployments using static AWS credentials map
them from the optional `hangar-mail` Secret. Other workloads receive no mail
AWS credentials.

The schema requires the SES account, topic, and queue to be internally
consistent enough for application startup validation. It cannot verify that
DNS, IAM, queue policy, configuration-set event destinations, or production
access are correct.

Follow [Amazon SES email operations](../aws-ses-email-operations.md) for the
complete DNS, IAM, SNS/SQS, secret, rollout, monitoring, and deliverability
procedure. The application security model is documented in
[Email delivery and OpenPGP](../email-delivery-and-openpgp.md).

## External object storage

```yaml
externalServices:
  objectStorage:
    endpoint: https://s3.example.com
    publicEndpoint: https://s3.example.com
    bucket: hangar
    importBucket: hangar-imports
    region: eu-central-1
    pathStyle: false
```

`endpoint` is used by API and worker Pods. `publicEndpoint` is used to construct
browser-facing presigned URLs; leave it empty only when it is identical to
`endpoint`. Set `pathStyle: true` only when required by the S3-compatible
provider. The production profile requires HTTPS for both endpoints. Credentials
come from the object-storage Secret, not this block. Presigned URLs are signed
for `region`; with `pathStyle: false` that includes work item export download
links.

Browsers fetch presigned URLs directly from object storage, so the chart adds
its origins to the frontends' Content-Security-Policy (`img-src`, `connect-src`
and `media-src`). Because the API always presigns against an endpoint, the
published API image signs path-style URLs on the `publicEndpoint` (else
`endpoint`) origin whatever `pathStyle` says, and that origin is always allowed.
With `pathStyle: false` the bucket's virtual-hosted origin is allowed as well,
unless the host is an IP address or the bucket is not a single DNS label. For
the example above both `https://s3.example.com` and
`https://hangar.s3.example.com` are allowed; with `pathStyle: true` only
`https://s3.example.com` is. Check the rendered `HANGAR_CSP_CONNECT_SRC` of the
web, admin and space Deployments before rollout. Add further storage origins,
such as a CDN in front of the bucket, with `contentSecurityPolicy.imgSrc` and
`contentSecurityPolicy.connectSrc`.

Server-side HEAD, GET, COPY, upload, and delete operations always use
`endpoint`; only local presigning uses `publicEndpoint`. Hangar never derives
either destination from an inbound request `Host` header. Treat both values as
trusted operator configuration, keep the internal endpoint off public ingress,
and verify the rendered API environment before rollout.

`importBucket` is a separate private bucket for short-lived CSV import sources.
Grant the API and worker read, write, and delete access to it, deny anonymous
access, and do not expose it through an Ingress, Gateway, CDN, or public bucket
policy. API startup creates the bucket when it is missing and the credentials
allow bucket creation. Each upload also performs an unsigned object lookup and
fails closed if anonymous access succeeds.

The evaluation profile uses the bundled SeaweedFS service internally while
presigning browser requests against the public Hangar origin. To complete that
same-origin flow, the chart routes `/<bucket>` to the SeaweedFS S3 port and adds
a narrowly scoped ingress-controller NetworkPolicy rule for that Pod. For the
default bucket, uploads therefore use `https://<public-host>/hangar`; the request
does not go to the frontend service. Bucket names that collide with Hangar's
reserved public route prefixes are rejected by the schema.

The evaluation route applies only to `bucket`. `importBucket` remains reachable
only by the API and workers over the internal object-storage Service.

Inside the evaluation Pod, SeaweedFS runs as a single `weed mini` process whose
filer and volume HTTP ports require JWT-signed requests; the keys are generated
at each start and never stored. Only the S3 port (`8333`) accepts requests from
clients, authenticated with the `existingSecrets.objectStorage` credentials.
Telemetry, the admin UI and WebDAV are disabled. None of this is configurable:
the evaluation store exposes S3 and nothing else.

Production does not render this proxy route. Its `publicEndpoint` must be
publicly reachable by browsers; `endpoint` may use a separate address reachable
only from the API and workers.

## Todoist import admission and worker

```yaml
todoistImports:
  enabled: false
  leaseSeconds: 120
  recoveryGraceSeconds: 30
  sourceRetentionHours: 24
  previewUserRate: 10/minute
  previewWorkspaceRate: 30/minute
  executeUserRate: 3/hour
  executeWorkspaceRate: 10/hour
  maxActivePerUser: 1
  maxActivePerWorkspace: 2
  maxRowsPerWorkspace24h: 50000
  maxActiveSourceBytesPerWorkspace: 10485760
  worker:
    replicas: 1
    concurrency: 2
    prefetchMultiplier: 1
    resources:
      requests: { cpu: 250m, memory: 512Mi }
      limits: { cpu: 2000m, memory: 2Gi }
    pdb:
      enabled: false
      maxUnavailable: 1
```

`enabled=false` is fail-closed: the chart does not render the import worker and
the API does not expose preview, execute, or cancellation mutations. Existing
history and reports remain available for incident recovery. When enabled, the
dedicated worker receives `HANGAR_WORKER_QUEUE=imports`; general and mail workers
do not consume that queue. Keep at least one import-worker and exactly one Beat
worker available.

Rates use strict `<positive integer>/(second|minute|hour|day)` syntax. The user
and workspace rates are separate cache keys, with workspace identity resolved by
the server rather than accepted from a client-controlled identifier. Atomic
fixed-window increments serialize admissions across API replicas. Valkey outages
fail closed with `503` before upload parsing for throttled requests. Numeric
settings are range-validated by the values schema and again at application
startup.

The active-job and source-byte settings are concurrent hard limits. The row
setting sums an append-only per-workspace admission ledger over the preceding 24
hours and is not a concurrency estimate. PostgreSQL row locks serialize
reservations and release each active reservation once at terminalization. A denied admission returns
`429`, stores no source, creates no job, and writes an append-only audit event.
Size the worker only after reviewing PostgreSQL connections, RabbitMQ queue
depth, Valkey availability, private-bucket capacity, source retention, and the
downstream write load. Increasing replicas or concurrency does not bypass the
admission budgets.

## NetworkPolicy

`networkPolicy.enabled` is fixed to `true`. The chart renders:

- default-deny ingress and egress for all release Pods;
- ingress-controller access to public components only;
- evaluation ingress-controller access to the bundled object-storage S3 port;
- internal Live/Space access to the API;
- application access to in-release dependencies;
- DNS access through the configured namespace and Pod selectors;
- public TCP 443 egress excluding private, reserved, cluster, metadata, and
  loopback networks; and
- explicit private egress entries.

Example private dependency exception:

```yaml
networkPolicy:
  privateEgress:
    - cidr: 10.20.30.10/32
      ports:
        - port: 5432
          protocol: TCP
```

Entries are IP-based. Kubernetes `NetworkPolicy` cannot express an FQDN
allowlist. If a dependency address changes, update the CIDR before traffic moves.
Use CNI-specific FQDN or L7 policies outside this chart only after reviewing how
they compose with the chart policies.

Ingress-controller peers are selected atomically with
`networkPolicy.ingressController.preset`. Named presets do not consume partial
selector maps: the schema requires `namespaceSelector` and `podSelector` to
remain empty, which prevents Helm's deep merge from retaining labels from
another controller.

| Preset         | Namespace                  | Pod label                                                            |
| -------------- | -------------------------- | -------------------------------------------------------------------- |
| `nginx`        | `ingress-nginx`            | `app.kubernetes.io/name=ingress-nginx`                               |
| `envoyGateway` | `envoy-gateway-system`     | `gateway.envoyproxy.io/owning-gateway-name=<effective gateway.name>` |
| `traefik`      | `traefik`                  | `app.kubernetes.io/name=traefik`                                     |
| `custom`       | operator-supplied selector | operator-supplied selector                                           |

`nginx` is the default. Gateway API cannot be enabled with the `nginx` preset.
The Envoy preset uses the explicit `gateway.name`, or the chart-generated
Gateway name when that field is empty. It selects the Envoy data-plane Pods,
not the Envoy Gateway controller.

Use `custom` when the controller is installed under different labels or in a
different namespace. Both selectors are mandatory and each must contain at
least one `matchLabels` entry:

```yaml
networkPolicy:
  ingressController:
    preset: custom
    namespaceSelector:
      matchLabels:
        kubernetes.io/metadata.name: edge-system
    podSelector:
      matchLabels:
        app.kubernetes.io/component: edge-proxy
```

The DNS selector still defaults to `kube-system` and `k8s-app=kube-dns`; change
it to match the actual cluster labels.

When upgrading values that previously overrode either ingress selector, choose
a named preset or set `preset: custom` and supply both complete selectors.
Selector-only and partial overrides are rejected instead of being deep-merged
with a controller preset.

## Images and registry credentials

Published charts contain immutable release digests. Source-chart defaults use an
all-zero digest deliberately and cannot be installed safely without release
staging.

Use `global.imagePullSecrets` for all Hangar application images:

```yaml
global:
  imagePullSecrets:
    - name: ghcr-pull
```

Use a component's `image.pullSecrets` for a narrower credential. Worker, beat,
and migrator Pods use `api.image.pullSecrets` because they run the API image.
Public release images currently pull anonymously, so a GHCR credential is not
required for `0.1.0`.

## Replicas and disruption budgets

| Component               | Replica rule              | Notes                                                                         |
| ----------------------- | ------------------------- | ----------------------------------------------------------------------------- |
| Web, admin, space, Live | One or more               | Defaults to two; PDB enabled by default                                       |
| API                     | Exactly one               | Startup side effects must be removed before horizontal scaling is supported   |
| Task worker             | One or more               | Scale only after queue and database capacity review                           |
| External worker         | One or more when enabled  | Webhooks, exports and other slow tasks; queues `external` and `bulk`          |
| Todoist import worker   | One or more when enabled  | Dedicated `imports` queue; concurrency and prefetch are independently bounded |
| Beat worker             | Exactly one               | No scheduler leader election                                                  |
| Migrator                | One Job per Helm revision | Bounded by deadline and retry values                                          |

Every component has resource requests and limits. Treat defaults as starting
points for evaluation, not a production sizing guarantee. Observe CPU,
memory, latency, queue depth, and dependency capacity before changing replicas.

PDBs protect only against voluntary disruptions. They do not provide application
or dependency high availability.

`api.gunicornWorkers` (1 to 16, default `2`) sets the worker processes of the API
Pod, and `api.databasePoolSize` (0 to 500, default `20`) the most database
connections each of them keeps open. Their product, doubled during an upgrade,
must fit the database; `0` turns the pool off. See
[API database connections](README.md#api-database-connections).

`worker.concurrency`, `externalWorker.concurrency` and `mail.worker.concurrency` set
the processes of each `worker`, `external-worker` and `mail-worker` Pod from chart
`0.9.16`, from 1 to 64. `null`, the default, means one per CPU core of the
node, up to 4, for `worker`; one per two cores, from 2 to 4, for `external-worker`; and
one per core, up to 2, for `mail-worker`. Each busy process holds one database
connection. Mail such as sign-in codes and password resets runs in `worker`, so
`mail.worker.concurrency` does not speed it up.

`externalWorker.enabled` (default `true`) runs webhooks, exports, project copies and
other slow tasks in `external-worker`, so that they do not delay the
rest, unless they have waited there for six hours. Webhooks can arrive later than up to
`0.9.15`, also on nodes with 4 cores. For more webhooks at the same time, raise
`externalWorker.concurrency` and `externalWorker.resources.limits.memory`. See
[Background worker processes](README.md#background-worker-processes). The user of an
external RabbitMQ needs rights to the queues `external` and `bulk`; see
[Provision external services](production-install.md#2-provision-external-services).

## Scheduling

`podDefaults` supplies shared node selectors, tolerations, affinity, topology
spread, and a termination grace period. Component templates combine these values
with their security constraints.

`live.shutdownTimeoutSeconds` (default `50`, 3 to 300) is how long Live may
take on SIGTERM to close its WebSockets, store open documents and disconnect
Redis before it exits 1. Rendering fails unless it is at least 2 s below
`podDefaults.terminationGracePeriodSeconds` (default `60`). See
[Live shutdown](README.md#live-shutdown).

Evaluation dependencies are fixed to `kubernetes.io/arch: amd64`. All application
images in `0.1.0` are also AMD64-only.

## Evaluation storage

Default requested capacities are:

| Dependency     | Capacity |
| -------------- | -------: |
| PostgreSQL     |    8 GiB |
| RabbitMQ       |    8 GiB |
| Valkey         |    4 GiB |
| Object storage |   10 GiB |

All four stateful services require persistent storage. Their PVCs are retained
where the underlying controller supports the configured retention policy. A
retained PVC is not a backup.

Set all four storage classes explicitly when a suitable default does not exist;
see [`evaluation-values.yaml`](../../charts/hangar/examples/evaluation-values.yaml).

## Observability and privacy

```yaml
observability:
  otlpEndpoint: ""
  metricsProtocol: grpc
```

An empty endpoint keeps telemetry export offline. Export requires both an
explicit HTTPS endpoint and application-level opt-in. `metricsProtocol` accepts
`grpc` or `http`. The General settings page reports whether these deployment
settings provide a valid collector, but never displays or edits its URL. The chart
does not install an OpenTelemetry collector.

The evaluation PostgreSQL starts with `evaluation-postgresql.args` set to
`-c log_min_error_statement=panic -c log_error_verbosity=terse -c jit=off`. The
first two log a failed statement without its text or the values of the rejected
row; the third stops PostgreSQL from compiling the work item list and board
queries on every request. Keep all three options when overriding `evaluation-postgresql.args`. To debug a database error, operators may lift `log_min_error_statement` and `log_error_verbosity` temporarily, then restore `panic` and `terse`. An external
PostgreSQL needs the same settings of its own; see
[Database error logging](README.md#database-error-logging) and
[PostgreSQL JIT compilation](README.md#postgresql-jit-compilation).
