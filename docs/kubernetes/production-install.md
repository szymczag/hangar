# Prepare a production-profile installation

This guide describes how to configure the Hangar Helm chart with external
stateful services. It is intended for platform engineers participating in
production qualification and design review.

> [!CAUTION]
> Hangar `0.1.0` is not supported for production. The production profile
> renders with secure defaults, but it has not completed the installation,
> upgrade, backup/restore, failure-recovery, security-review, or compatibility
> gates required for production support. Do not place critical data or users on
> this release.

## Architecture

The production profile deploys only Hangar application workloads:

- web, administration, and spaces frontends;
- API and Live services;
- task and beat workers; and
- one revision-scoped migration Job.

You must provide PostgreSQL, a Redis-compatible Valkey service, RabbitMQ, and
S3-compatible object storage. Kubernetes ingress replaces the standalone Hangar
proxy image.

## 1. Record the qualification environment

Before rendering the chart, record:

- Kubernetes server version and distribution;
- Helm version;
- node architecture;
- ingress-controller name and version;
- CNI name, version, and `NetworkPolicy` enforcement mode;
- CSI driver and storage backend used by any cluster-local infrastructure;
- external-service products, versions, endpoints, and TLS modes; and
- backup, restore, retention, and recovery-point procedures.

The current chart boundary is Kubernetes 1.30–1.36, including Kubernetes 1.36.2,
Helm 4.2, and AMD64. A complete external-service version matrix has not yet been
published.

## 2. Provision external services

Provision dedicated, least-privilege identities for Hangar:

| Service        | Required interface                                            | Operator responsibilities                                                   |
| -------------- | ------------------------------------------------------------- | --------------------------------------------------------------------------- |
| PostgreSQL     | Authenticated PostgreSQL URL                                  | Database lifecycle, TLS, backups, restore tests, capacity, and availability |
| Valkey         | Authenticated Redis-protocol URL                              | TLS, persistence, eviction policy, capacity, and availability               |
| RabbitMQ       | Authenticated AMQP URL                                        | TLS, virtual host, queue durability, capacity, and availability             |
| Object storage | HTTPS S3-compatible endpoint, bucket, region, and credentials | Bucket policy, versioning, encryption, lifecycle, backups, and availability |

For a `rediss://` Valkey URL, the API verifies the server certificate and
hostname against the system CA bundle. The chart does not mount a custom CA
bundle, so the Valkey certificate must chain to a public CA. As a temporary
measure for a private CA, append `?ssl_cert_reqs=none` to the URL in the cache
Secret. This turns verification off, as earlier releases did.

Hangar's current Celery/Kombu stack can create transient, non-exclusive reply
queues. Verify compatibility with your RabbitMQ release. RabbitMQ 4.x may require
the `transient_nonexcl_queues` deprecated feature to be permitted until the
application stack no longer declares those queues.

The RabbitMQ user needs the rights to configure, write and read the queues and
exchanges `celery`, `email` and `imports`, from chart `0.9.16` also `external` and
`bulk`, and to write to the default exchange (`amq.default`). Celery also uses its own
control queues, so full rights (`.*`) on a virtual host of Hangar's own are the simplest
choice. To check, run `rabbitmqctl list_permissions -p <virtual host>`: the three
patterns, for configure, write and read, must match these names. Without the rights to
`external` and `bulk`, RabbitMQ answers `ACCESS_REFUSED`, webhooks and exports are not
queued, and `external-worker` cannot read them. From `0.9.17`, and with
RabbitMQ 4.2.7, 4.3.1 or later, the log of `worker` then names every five minutes each of
the two queues to which the user has no rights at all. Older RabbitMQ releases do not
refuse this check. There, `external-worker` stops at its next start with
`Unrecoverable error: AccessRefused`, which names the queue. If tasks wait in the queue, `worker` advises
to start the external worker; that does not help until the user has the rights.

Configure PostgreSQL to log failed statements without their text or row
values: set `log_min_error_statement = panic` and `log_error_verbosity = terse`
in the server configuration or the managed service's parameters. Either value
left at its default can write a password hash or personal data to the database
log. To debug a database error, operators may lift `log_min_error_statement` and `log_error_verbosity` temporarily, then restore `panic` and `terse`. See [Database error logging](README.md#database-error-logging).

Turn off PostgreSQL's just-in-time compilation for the Hangar role with
`ALTER ROLE <role> SET jit = off;`, before the first installation or followed by
a restart of the API, worker and scheduler Pods, because it applies to new
connections only. Without it, lists and boards of projects with roughly 1,000
work items or more load slower. Do not pass the option in `DATABASE_URL` behind
PgBouncer, which then refuses every connection. See
[PostgreSQL JIT compilation](README.md#postgresql-jit-compilation).

Allow the API up to 80 database connections, which it can reach during an
upgrade with the default values, and more for the workers and the scheduler, or
lower `api.databasePoolSize`. See
[API database connections](README.md#api-database-connections).

Do not use provider administrator credentials. Restrict every identity to the
single database, cache scope, virtual host, or bucket required by Hangar.

## 3. Establish network paths

The chart applies default-deny ingress and egress policies. Public HTTPS egress
on TCP 443 is allowed, while private, loopback, link-local, carrier-grade NAT,
and cluster address ranges are denied unless explicitly listed.

For each private dependency, add the narrowest destination CIDR and port to
`networkPolicy.privateEgress`. Do not add an entire RFC1918 range when a `/32` or
smaller routed subnet is available.

Confirm that:

- DNS resolves dependencies to the intended addresses;
- service-side TLS certificates validate from the Hangar Pods;
- cloud firewalls and security groups admit only the required sources;
- the selected CNI enforces both IPv4 and IPv6 policy as applicable; and
- no dependency management interface is exposed through the Hangar Ingress.

## 4. Create the namespace and TLS Secret

```bash
export CHART_VERSION=0.1.0
export RELEASE_NAME=hangar
export NAMESPACE=hangar
export HANGAR_HOST=hangar.example.com

kubectl create namespace "$NAMESPACE"
kubectl label namespace "$NAMESPACE" \
  pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/audit=restricted \
  pod-security.kubernetes.io/warn=restricted

kubectl --namespace "$NAMESPACE" create secret tls hangar-tls \
  --cert=/secure/path/tls.crt \
  --key=/secure/path/tls.key
```

Use your certificate-management system instead when it owns the TLS Secret.

## 5. Create application Secrets

When enabling Google Calendar trainer capacity, add a dedicated Fernet keyring
as `CALENDAR_TOKEN_ENCRYPTION_KEYS` to the `hangar-application` Secret. Enable
the Google Calendar API and register the exact public
`/auth/google/calendar/callback/` URI before rollout. Do not enable the chart
value first: application startup intentionally fails closed without the key.

Create these resources through an external secret operator or another managed
secret-delivery workflow:

| Default Secret          | Required key                                 | Consumer                          |
| ----------------------- | -------------------------------------------- | --------------------------------- |
| `hangar-application`    | `SECRET_KEY`                                 | API, workers, migrator            |
| `hangar-live`           | `LIVE_SERVER_SECRET_KEY`                     | Live, general and external worker |
| `hangar-database`       | `DATABASE_URL`                               | API, workers, migrator            |
| `hangar-cache`          | `REDIS_URL`                                  | API, Live, workers, migrator      |
| `hangar-queue`          | `AMQP_URL`                                   | API and workers                   |
| `hangar-object-storage` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | API and task worker               |

The chart references existing Secrets. It does not generate credentials, read
Secrets through Kubernetes RBAC, or copy secret values into the Helm release.
Avoid `--set` for credentials and do not commit populated Secret manifests.

If the object-storage `publicEndpoint` resolves to private address space from
the Live pod, add only its exact hostname to `live.pdfAssetAllowedHosts`.
Normally `publicEndpoint` is the public Hangar/object-storage origin and this
allowlist remains empty.

Encode reserved characters in connection URLs. Require transport security at
each external-service boundary; the chart cannot add TLS to a plaintext
connection URL.

## 6. Prepare production values

Download the release-matched example:

```bash
curl --fail --location --silent --show-error \
  --output production-values.yaml \
  https://raw.githubusercontent.com/szymczag/hangar/hangar-v0.1.0/charts/hangar/examples/production-values.yaml
```

At minimum, set:

- `publicUrl.host`;
- `ingress.className`, TLS Secret, and controller annotations;
- `externalServices.objectStorage` internal/public endpoints, public upload
  bucket, private import bucket, region, and addressing mode;
- `todoistImports`, leaving it disabled unless the private bucket, PostgreSQL,
  Valkey, RabbitMQ, Beat, dedicated worker capacity, and monitoring have been
  qualified together;
- the `networkPolicy.ingressController` preset and DNS selectors for your
  cluster; and
- `networkPolicy.privateEgress` for every private dependency address and port.

Review the [configuration reference](configuration.md) before changing replicas,
resources, scheduling, PDBs, application policy, or observability settings.

## 7. Render and review

`helm template` checks the chart's `kubeVersion` range against a built-in
default when it does not talk to the cluster, and newer Helm releases default
to a Kubernetes version newer than the chart supports. Pass the version of the
target cluster, as shown by `kubectl version`, with `--kube-version`.

```bash
export KUBE_VERSION=REPLACE_ME   # the cluster's server version, e.g. 1.34.2

helm template "$RELEASE_NAME" oci://ghcr.io/szymczag/charts/hangar \
  --version "$CHART_VERSION" \
  --kube-version "$KUBE_VERSION" \
  --namespace "$NAMESPACE" \
  --values production-values.yaml \
  > rendered.yaml
```

The review must confirm that:

- every Hangar image is referenced by an immutable digest;
- no bundled PostgreSQL, Valkey, RabbitMQ, or object-storage workload renders;
- every workload uses the Restricted-compatible security context;
- no RBAC resource or ServiceAccount token mount renders;
- all expected NetworkPolicies render with correct selectors and CIDRs;
- the Ingress uses the intended hostname, class, TLS Secret, and annotations;
- resource requests and limits match the capacity plan; and
- `todoistImports.enabled=true` renders exactly one dedicated `imports`-queue
  worker group with bounded concurrency/prefetch and no public import-bucket route;
- no Secret value appears in `rendered.yaml`.

Run policy and admission checks used by the target cluster against this rendered
file before installation.

## 8. Install in a qualification environment

Only proceed in a non-critical qualification environment with tested backups:

```bash
helm upgrade --install "$RELEASE_NAME" \
  oci://ghcr.io/szymczag/charts/hangar \
  --version "$CHART_VERSION" \
  --namespace "$NAMESPACE" \
  --values production-values.yaml \
  --rollback-on-failure \
  --wait \
  --wait-for-jobs \
  --timeout 20m
```

Follow [installation verification](operations.md#verify-a-release), then test
authentication, project operations, uploads, object downloads, WebSockets,
background tasks, email or webhook integrations in scope, and negative network
paths.

## Production acceptance gates

Do not describe a production-profile installation as supported until evidence
exists for all of the following:

- clean install with the exact external-service versions;
- upgrade from the minimum supported Hangar version;
- coordinated PostgreSQL and object-storage backup and clean-environment restore;
- recovery from a deliberately failed migration;
- documented rollback decisions for compatible and incompatible migrations;
- ingress routing, WebSockets, trusted headers, request limits, and TLS redirects;
- credential rotation without secret disclosure;
- vulnerability, license, SBOM, provenance, and signature review;
- positive and negative CNI policy tests; and
- sustained workload, disruption, and capacity tests.

The normative status is maintained in the
[release qualification checklist](../kubernetes-deployment-plan.md#release-qualification-checklist).
