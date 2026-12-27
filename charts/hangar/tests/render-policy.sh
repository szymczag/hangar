#!/usr/bin/env bash

set -euo pipefail

chart_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
repo_root="$(cd "$chart_dir/../.." && pwd)"
tmp_parent="${TMPDIR:-$repo_root/.local/chart-tests}"
mkdir -p "$tmp_parent"
tmp_dir="$(mktemp -d "$tmp_parent/render-policy.XXXXXX")"
trap 'rm -rf "$tmp_dir"' EXIT

production_render="$tmp_dir/production.yaml"
evaluation_render="$tmp_dir/evaluation.yaml"
boundary_render="$tmp_dir/boundary.yaml"
gateway_render="$tmp_dir/gateway.yaml"
evaluation_gateway_render="$tmp_dir/evaluation-gateway.yaml"
traefik_render="$tmp_dir/traefik.yaml"
imports_render="$tmp_dir/imports.yaml"
calendar_render="$tmp_dir/calendar.yaml"
kube_version="${KUBE_VERSION:-1.36.2}"

fail() {
    echo "render-policy: $*" >&2
    exit 1
}

assert_absent() {
    local pattern="$1"
    local file="$2"
    local description="$3"

    if grep -Eq "$pattern" "$file"; then
        fail "$description"
    fi
}

assert_present() {
    local pattern="$1"
    local file="$2"
    local description="$3"

    if ! grep -Eq "$pattern" "$file"; then
        fail "$description"
    fi
}

assert_invalid() {
    local description="$1"
    shift

    if helm template invalid "$chart_dir" --namespace hangar --kube-version "$kube_version" "$@" >/dev/null 2>&1; then
        fail "schema accepted invalid values: $description"
    fi
}

# Exercise both declared compatibility edges and reject adjacent unsupported
# minors so Chart.yaml cannot drift away from the tested range.
helm template minimum-kubernetes "$chart_dir" --namespace hangar --kube-version 1.30.0 >/dev/null
for unsupported_kube_version in 1.29.0 1.37.0; do
    if helm template unsupported-kubernetes "$chart_dir" \
        --namespace hangar \
        --kube-version "$unsupported_kube_version" >/dev/null 2>&1; then
        fail "Chart.yaml accepted unsupported Kubernetes $unsupported_kube_version"
    fi
done

helm lint "$chart_dir" --kube-version "$kube_version"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" >"$production_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --values "$chart_dir/ci/evaluation-values.yaml" >"$evaluation_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set application.fileSizeLimit=1073741824 \
    --set application.signedUrlExpiration=86400 \
    --set application.hardDeleteAfterDays=3650 \
    --set application.numProxies=10 \
    --set-string 'live.pdfAssetAllowedHosts[0]=storage.internal' >"$boundary_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set gateway.enabled=true \
    --set gateway.create=true \
    --set-string gateway.name=public-mtls \
    --set-string networkPolicy.ingressController.preset=envoyGateway >"$gateway_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --values "$chart_dir/ci/evaluation-values.yaml" \
    --set gateway.enabled=true \
    --set gateway.create=true \
    --set-string gateway.name=public-mtls \
    --set-string networkPolicy.ingressController.preset=envoyGateway >"$evaluation_gateway_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set-string networkPolicy.ingressController.preset=traefik >"$traefik_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set todoistImports.enabled=true \
    --set todoistImports.worker.replicas=2 \
    --set todoistImports.worker.pdb.enabled=true >"$imports_render"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set googleCalendarCapacity.enabled=true >"$calendar_render"
helm template custom "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set-string networkPolicy.ingressController.preset=custom \
    --set-string 'networkPolicy.ingressController.namespaceSelector.matchLabels.kubernetes\.io/metadata\.name=edge-system' \
    --set-string networkPolicy.ingressController.podSelector.matchLabels.app=edge-proxy >/dev/null

for render in "$production_render" "$evaluation_render" "$imports_render"; do
    image_count="$(grep -Ec '^[[:space:]]+image:' "$render")"
    restricted_count="$(grep -Ec '^[[:space:]]+allowPrivilegeEscalation: false$' "$render")"
    readonly_count="$(grep -Ec '^[[:space:]]+readOnlyRootFilesystem: true$' "$render")"

    [[ "$image_count" -gt 0 ]] || fail "no container images found in $render"
    [[ "$restricted_count" -eq "$image_count" ]] || fail "every container must disable privilege escalation in $render"
    [[ "$readonly_count" -eq "$image_count" ]] || fail "every container must use a read-only root filesystem in $render"

    while IFS= read -r image_line; do
        [[ "$image_line" == *@sha256:* ]] || fail "mutable image reference in $render: $image_line"
    done < <(grep -E '^[[:space:]]+image:' "$render")

    assert_absent '^[[:space:]]+hostPath:' "$render" "hostPath volumes are forbidden in $render"
    assert_absent '^kind: (Role|RoleBinding|ClusterRole|ClusterRoleBinding)$' "$render" "application RBAC is forbidden in $render"
    assert_absent '^automountServiceAccountToken: true$|^[[:space:]]+automountServiceAccountToken: true$' "$render" "service-account token automounting must never be enabled in $render"
    assert_absent 'image:.*:latest(["[:space:]]|$)' "$render" "latest image tags are forbidden in $render"
    assert_absent '^  name: [^[:space:]]*[A-Z]' "$render" "resource names must be lowercase DNS names in $render"
    assert_present '^kind: NetworkPolicy$' "$render" "network policies must render in $render"
    assert_present '^[[:space:]]+seccompProfile:$' "$render" "RuntimeDefault seccomp must render in $render"
    assert_present '^  FILE_SIZE_LIMIT: "5242880"$' "$render" "file-size limit must render as an exact decimal integer"
    assert_present '^  SIGNED_URL_EXPIRATION: "3600"$' "$render" "signed-URL expiration must render as an exact decimal integer"
    assert_present '^  HARD_DELETE_AFTER_DAYS: "60"$' "$render" "hard-delete retention must render as an exact decimal integer"
    assert_present '^  NUM_PROXIES: ""$' "$render" "an unset proxy hop count must keep the API default"
    assert_present '^  ANON_RATE_LIMIT: "30/minute"$' "$render" "the anonymous rate must default to the API default"
    assert_present '^  INSTANCE_RATE_LIMIT: "300/minute"$' "$render" "the page load rate must default to the API default"
    assert_present '^  ISSUE_EXPORT_RATE_LIMIT: "10/hour"$' "$render" "the work item export rate must default to the API default"
    assert_present '^  UNBOUND_IMAGE_SWEEP: "dry-run"$' "$render" "the unbound-image sweep must default to dry-run"
    assert_present '^  IMPORT_S3_BUCKET_NAME: "hangar-imports"$' "$render" "private import bucket must be configured"
    assert_absent '^[[:space:]]+(FILE_SIZE_LIMIT|SIGNED_URL_EXPIRATION|HARD_DELETE_AFTER_DAYS): "?[-+0-9.]+[eE][-+0-9]+' "$render" "integer application settings must not use exponent notation"
    redis_url_consumers="$(grep -Ec '^[[:space:]]+- name: REDIS_URL$' "$render")"
    expected_redis_consumers=6
    [[ "$render" != "$imports_render" ]] || expected_redis_consumers=7
    [[ "$redis_url_consumers" -eq "$expected_redis_consumers" ]] || fail "API, Live, workers, and migrator must each receive REDIS_URL in $render"
    api_probe_host_headers="$(grep -Ec '^[[:space:]]+- name: Host$' "$render")"
    [[ "$api_probe_host_headers" -eq 3 ]] || fail "every API HTTP probe must send the configured public host in $render"
    assert_present '^            - name: API_DATABASE_POOL_SIZE$' "$render" "the API must receive its database pool size"
    [[ "$(grep -A1 -E '^[[:space:]]+- name: API_DATABASE_POOL_SIZE$' "$render" | grep -Ec 'value: "20"$')" -eq 1 ]] || fail "the database pool must default to 20 connections, for the API only, in $render"
    assert_present '^              deadline = time\.monotonic\(\) \+ 300$' "$render" "migrator must wait a bounded time for its database"
    assert_present '^              exec \./bin/docker-entrypoint-migrator\.sh$' "$render" "migrator entrypoint must run after its database wait"
done

# Slow tasks: the setting that fills the queue and the worker that reads it
# come from one value, also when a values file has never heard of it.
external_worker_state() {
    local render="$tmp_dir/external-worker.yaml"
    helm template hangar "$1" --namespace hangar --kube-version "$kube_version" "${@:2}" >"$render"
    echo "$(sed -nE 's/^  EXTERNAL_QUEUE_ENABLED: "(.*)"$/\1/p' "$render") $(grep -Ec '^[[:space:]]+value: external$' "$render" || true)"
}
[[ "$(external_worker_state "$chart_dir")" == "1 1" ]] || fail "the default must route slow tasks and run their worker"
[[ "$(external_worker_state "$chart_dir" --set externalWorker.enabled=false)" == "0 0" ]] || fail "without the external worker nothing may be routed to it"
[[ "$(external_worker_state "$chart_dir" --set externalWorker=null)" == "0 0" ]] || fail "values without externalWorker must render neither"
assert_present '^        values: \[.*external-worker.*\]$' "$production_render" "the external worker must be in the egress policy"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set externalWorker.replicas=2 --set externalWorker.pdb.enabled=true >"$tmp_dir/external-pdb.yaml"
assert_present '^kind: PodDisruptionBudget$' "$tmp_dir/external-pdb.yaml" "the enabled multi-replica external worker must render a PDB"

assert_absent '^  name: hangar-hangar-import-worker$' "$production_render" "disabled imports must not render an import worker"
assert_present '^  name: hangar-hangar-import-worker$' "$imports_render" "enabled imports must render the dedicated worker"
assert_present '^[[:space:]]+value: imports$' "$imports_render" "the dedicated worker must consume only the imports queue"
assert_present '^  TODOIST_IMPORTS_ENABLED: "1"$' "$imports_render" "enabled imports must reach every application workload"
assert_present '^  TODOIST_IMPORT_MAX_ACTIVE_SOURCE_BYTES_PER_WORKSPACE: "10485760"$' "$imports_render" "import byte limits must render as exact decimal integers"
assert_present '^kind: PodDisruptionBudget$' "$imports_render" "the enabled multi-replica import worker must render a PDB"
assert_absent '^[[:space:]]+TODOIST_IMPORT_[A-Z_]+: "?[-+0-9.]+[eE][-+0-9]+' "$imports_render" "import integer settings must not use exponent notation"

assert_present '^  ENABLE_GOOGLE_CALENDAR_CAPACITY: "1"$' "$calendar_render" "enabled calendar capacity must reach every application workload"
assert_present '^  CALENDAR_CAPACITY_USER_RATE: "20/minute"$' "$calendar_render" "calendar user admission rate must render"
assert_present '^  CALENDAR_CAPACITY_WORKSPACE_RATE: "60/minute"$' "$calendar_render" "calendar workspace admission rate must render"
calendar_key_consumers="$(grep -Ec '^[[:space:]]+- name: CALENDAR_TOKEN_ENCRYPTION_KEYS$' "$calendar_render")"
[[ "$calendar_key_consumers" -eq 5 ]] || fail "API, workers, and migrator must receive the calendar token keyring when enabled"
assert_absent '^[[:space:]]+- name: CALENDAR_TOKEN_ENCRYPTION_KEYS$' "$production_render" "disabled calendar capacity must not mount its keyring"

assert_present '^  FILE_SIZE_LIMIT: "1073741824"$' "$boundary_render" "maximum file-size limit must render as an exact decimal integer"
assert_present '^  SIGNED_URL_EXPIRATION: "86400"$' "$boundary_render" "maximum signed-URL expiration must render as an exact decimal integer"
assert_present '^  HARD_DELETE_AFTER_DAYS: "3650"$' "$boundary_render" "maximum hard-delete retention must render as an exact decimal integer"
assert_present '^  NUM_PROXIES: "10"$' "$boundary_render" "maximum proxy hop count must render as an exact decimal integer"
assert_absent '^[[:space:]]+(FILE_SIZE_LIMIT|SIGNED_URL_EXPIRATION|HARD_DELETE_AFTER_DAYS): "?[-+0-9.]+[eE][-+0-9]+' "$boundary_render" "maximum integer application settings must not use exponent notation"
assert_present '^  PDF_ASSET_ALLOWED_HOSTS: "storage.internal"$' "$boundary_render" "Live PDF asset hostname allowlist must render exactly"
assert_present '^  LIVE_SHUTDOWN_TIMEOUT_SECONDS: "50"$' "$production_render" "Live shutdown deadline must render below the termination grace period"
live_secret_consumers="$(grep -Ec '^[[:space:]]+- name: LIVE_SERVER_SECRET_KEY$' "$production_render")"
[[ "$live_secret_consumers" -eq 3 ]] || fail "only Live, the general and the external worker must receive LIVE_SERVER_SECRET_KEY"

assert_absent '^kind: Ingress$' "$gateway_render" "Gateway API mode must not render an NGINX Ingress"
assert_present '^kind: Gateway$' "$gateway_render" "Gateway API mode must render a Gateway when create is enabled"
gateway_route_count="$(grep -Ec '^kind: HTTPRoute$' "$gateway_render")"
[[ "$gateway_route_count" -eq 6 ]] || fail "Gateway API mode must render redirect, admin, spaces, live, API, and web routes"
for path in /god-mode /spaces /live /api; do
    assert_present "^[[:space:]]+value: ${path}$" "$gateway_render" "Gateway route is missing ${path}"
    assert_present "^[[:space:]]+replaceFullPath: ${path}/$" "$gateway_render" "Gateway route does not normalize ${path}"
done
assert_present '^[[:space:]]+value: /$' "$gateway_render" "Gateway route is missing the web root"
assert_present '^[[:space:]]+statusCode: 308$' "$gateway_render" "Gateway trailing-slash redirects must preserve the request method"
assert_present '^[[:space:]]+- name: X-Forwarded-Proto$' "$gateway_render" "Gateway API route must set X-Forwarded-Proto"
assert_present '^[[:space:]]+- name: X-Forwarded-Host$' "$gateway_render" "Gateway API route must set X-Forwarded-Host"
assert_present '^[[:space:]]+- name: X-Forwarded-Port$' "$gateway_render" "Gateway API route must set X-Forwarded-Port"
assert_present '^[[:space:]]+kubernetes\.io/metadata\.name: envoy-gateway-system$' "$gateway_render" "Envoy Gateway preset must select the data-plane namespace"
assert_present '^[[:space:]]+gateway\.envoyproxy\.io/owning-gateway-name: public-mtls$' "$gateway_render" "Envoy Gateway preset must select Pods owned by the configured Gateway"
assert_absent '^[[:space:]]+app\.kubernetes\.io/name: ingress-nginx$' "$gateway_render" "Envoy Gateway preset must not retain the NGINX Pod label"
evaluation_gateway_route_count="$(grep -Ec '^kind: HTTPRoute$' "$evaluation_gateway_render")"
[[ "$evaluation_gateway_route_count" -eq 7 ]] || fail "evaluation Gateway mode must add exactly one object-storage route"
assert_present '^  name: hangar-hangar-object-storage$' "$evaluation_gateway_render" "evaluation Gateway mode must render an object-storage HTTPRoute"
assert_present '^[[:space:]]+value: "/hangar"$' "$evaluation_gateway_render" "evaluation Gateway mode must route the presigned bucket path"
assert_present '^[[:space:]]+port: 8333$' "$evaluation_gateway_render" "evaluation Gateway mode must route to the S3 service port"
assert_present '^[[:space:]]+kubernetes\.io/metadata\.name: traefik$' "$traefik_render" "Traefik preset must select the conventional controller namespace"
assert_present '^[[:space:]]+app\.kubernetes\.io/name: traefik$' "$traefik_render" "Traefik preset must select Traefik Pods"
assert_absent '^[[:space:]]+app\.kubernetes\.io/name: ingress-nginx$' "$traefik_render" "Traefik preset must not retain the NGINX Pod label"
for variable in VITE_ADMIN_BASE_URL VITE_SPACE_BASE_URL VITE_LIVE_BASE_URL VITE_WEB_BASE_URL VITE_API_BASE_URL; do
    assert_present "^[[:space:]]+${variable}: \\\"https://hangar.example.com\\\",?$" "$production_render" "frontend runtime config is missing ${variable}"
done
assert_present '^[[:space:]]+VITE_LIVE_BASE_PATH: "/live",?$' "$production_render" "frontend runtime config is missing the Live base path"

assert_absent 'Source: hangar/charts/evaluation' "$production_render" "production must not render evaluation dependencies"
assert_present 'Source: hangar/charts/evaluation-postgresql' "$evaluation_render" "evaluation PostgreSQL did not render"
assert_present '^[[:space:]]+- log_min_error_statement=panic$' "$evaluation_render" "evaluation PostgreSQL must not log the text of failed statements"
assert_present '^[[:space:]]+- log_error_verbosity=terse$' "$evaluation_render" "evaluation PostgreSQL must not log row detail for failed statements"
assert_present '^[[:space:]]+- jit=off$' "$evaluation_render" "evaluation PostgreSQL must not compile queries just in time"
assert_present 'Source: hangar/charts/evaluation-rabbitmq' "$evaluation_render" "evaluation RabbitMQ did not render"
assert_present '^[[:space:]]+deprecated_features\.permit\.transient_nonexcl_queues = true$' "$evaluation_render" "evaluation RabbitMQ must permit the queue type required by Celery"
assert_present 'Source: hangar/charts/evaluation-valkey' "$evaluation_render" "evaluation Valkey did not render"
assert_present '^  name: hangar-hangar-evaluation-object-storage$' "$evaluation_render" "evaluation object storage did not render"
assert_present 'WEED_JWT_SIGNING_KEY WEED_JWT_SIGNING_READ_KEY WEED_JWT_FILER_SIGNING_KEY WEED_JWT_FILER_SIGNING_READ_KEY' "$evaluation_render" "evaluation object storage must sign filer and volume traffic"
assert_present '^[[:space:]]+-master\.telemetry=false -admin\.ui=false -webdav=false$' "$evaluation_render" "evaluation object storage must disable telemetry, the admin UI and WebDAV"
assert_present '^automountServiceAccountToken: false$' "$evaluation_render" "evaluation service accounts must disable token mounting"
dependency_service_account_uses="$(grep -Ec '^[[:space:]]+serviceAccountName: hangar-evaluation-dependencies$' "$evaluation_render")"
[[ "$dependency_service_account_uses" -eq 4 ]] || fail "every evaluation dependency Pod must use the tokenless dependency ServiceAccount"
assert_present 'AWS_S3_ENDPOINT_URL: "http://hangar-hangar-evaluation-object-storage:8333"' "$evaluation_render" "evaluation object storage endpoint is incorrect"
assert_present 'AWS_S3_PUBLIC_ENDPOINT_URL: "https://hangar-evaluation.example.com"' "$evaluation_render" "evaluation presigning must use the routed public origin"
assert_present 'AWS_S3_PUBLIC_ENDPOINT_URL: "https://s3.example.com"' "$production_render" "production presigning must use the public object-storage endpoint"
evaluation_object_storage_ingress_paths="$(grep -Ec '^[[:space:]]+- path: "/hangar"$' "$evaluation_render")"
[[ "$evaluation_object_storage_ingress_paths" -eq 1 ]] || fail "evaluation Ingress must route the presigned bucket path exactly once"
assert_absent '^[[:space:]]+- path: "/hangar-imports"$' "$evaluation_render" "private import bucket must not have a public Ingress route"
assert_absent '^[[:space:]]+value: /hangar-imports$' "$evaluation_gateway_render" "private import bucket must not have a public HTTPRoute"
assert_present '^  name: hangar-hangar-evaluation-object-storage-ingress$' "$evaluation_render" "evaluation object storage must allow ingress-controller traffic"
assert_absent '^[[:space:]]+- path: "/hangar"$' "$production_render" "production must not proxy object storage through the Hangar origin"

# The frontends' CSP must allow the origins the API actually presigns. With an
# endpoint, the API image's botocore signs path-style URLs on the endpoint's
# origin whatever pathStyle says; the bucket's virtual-hosted subdomain is
# allowed as well unless pathStyle is set, the host is an IP address, or the
# bucket is not a single DNS label.
assert_storage_csp() {
    local description="$1"
    local expected="$2"
    shift 2
    local render="$tmp_dir/storage-csp.yaml"
    local variable values

    helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" "$@" >"$render"
    for variable in HANGAR_CSP_IMG_SRC HANGAR_CSP_CONNECT_SRC HANGAR_CSP_MEDIA_SRC; do
        values="$(grep -A1 -E "^[[:space:]]+- name: ${variable}$" "$render" | sed -nE 's/^[[:space:]]+value: (.*)$/\1/p' | sort -u)"
        [[ "$values" == "\"$expected\"" ]] ||
            fail "$description: $variable must be \"$expected\" in every frontend, got: ${values//$'\n'/ | }"
    done
}

assert_storage_csp "virtual-hosted default storage CSP" \
    "https://s3.example.com https://hangar.s3.example.com"
assert_storage_csp "path-style storage CSP" \
    "https://s3.example.com" \
    --set externalServices.objectStorage.pathStyle=true
assert_storage_csp "public-endpoint storage CSP" \
    "https://files.example.com:8443 https://hangar.files.example.com:8443" \
    --set-string externalServices.objectStorage.publicEndpoint=https://files.example.com:8443
assert_storage_csp "IPv4 endpoint storage CSP" \
    "https://192.0.2.10:9000" \
    --set-string externalServices.objectStorage.endpoint=https://192.0.2.10:9000
assert_storage_csp "IPv6 endpoint storage CSP" \
    "https://[2001:db8::1]:9000" \
    --set-string 'externalServices.objectStorage.endpoint=https://[2001:db8::1]:9000'
assert_storage_csp "dotted bucket storage CSP" \
    "https://s3.example.com" \
    --set-string externalServices.objectStorage.bucket=hangar.uploads
assert_storage_csp "evaluation storage CSP" \
    "https://hangar-evaluation.example.com" \
    --values "$chart_dir/ci/evaluation-values.yaml"

# application.unboundImageSweep and application.issueExportRateLimit reach the
# API, every worker, the scheduler and the migrator through the API ConfigMap:
# each container running the API image reads that ConfigMap, and none sets
# either name on its own, so all of them import the same settings.
assert_api_settings() {
    local sweep="$1"
    local rate="$2"
    local expected_api_image_containers="$3"
    shift 3
    local render="$tmp_dir/api-settings.yaml"
    local api_image_containers api_config_consumers

    helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" "$@" >"$render"
    [[ "$(grep -Ec '^  UNBOUND_IMAGE_SWEEP: ' "$render")" -eq 1 ]] || fail "UNBOUND_IMAGE_SWEEP must render once"
    [[ "$(grep -Ec '^  ISSUE_EXPORT_RATE_LIMIT: ' "$render")" -eq 1 ]] || fail "ISSUE_EXPORT_RATE_LIMIT must render once"
    assert_present "^  UNBOUND_IMAGE_SWEEP: \"${sweep}\"$" "$render" "UNBOUND_IMAGE_SWEEP must render as ${sweep}"
    assert_present "^  ISSUE_EXPORT_RATE_LIMIT: \"${rate}\"$" "$render" "ISSUE_EXPORT_RATE_LIMIT must render as ${rate}"
    assert_absent '^[[:space:]]+- name: (UNBOUND_IMAGE_SWEEP|ISSUE_EXPORT_RATE_LIMIT)$' "$render" \
        "no container may override the API ConfigMap's sweep mode or export rate"
    api_image_containers="$(grep -Ec '^[[:space:]]+image: "[^"]*/hangar-api@sha256:' "$render")"
    api_config_consumers="$(grep -A1 -E '^[[:space:]]+- configMapRef:$' "$render" | grep -Ec '^[[:space:]]+name: hangar-hangar-api$')"
    [[ "$api_image_containers" -eq "$expected_api_image_containers" ]] ||
        fail "expected $expected_api_image_containers API-image containers, got $api_image_containers"
    [[ "$api_config_consumers" -eq "$api_image_containers" ]] ||
        fail "every API-image container must read the API ConfigMap ($api_config_consumers of $api_image_containers)"
}

api_settings_values="$tmp_dir/api-settings-values.yaml"
mail_values="$tmp_dir/mail-values.yaml"
cat >"$mail_values" <<'MAIL'
mail:
  enabled: true
  ses:
    accountId: "123456789012"
    eventsQueueUrl: https://sqs.eu-central-1.amazonaws.com/123456789012/hangar-mail-events
    eventsTopicArn: arn:aws:sns:eu-central-1:123456789012:hangar-mail-events
  serviceAccount:
    name: hangar-mail
MAIL

# Defaults: the API, the default and the external worker, the scheduler and the migrator.
assert_api_settings dry-run 10/hour 5
# With every optional worker: the mail and import workers as well.
assert_api_settings dry-run 10/hour 7 --values "$mail_values" --set todoistImports.enabled=true
for sweep in off dry-run on; do
    assert_api_settings "$sweep" 10/hour 5 --set-string "application.unboundImageSweep=$sweep"
    printf 'application:\n  unboundImageSweep: "%s"\n' "$sweep" >"$api_settings_values"
    assert_api_settings "$sweep" 10/hour 7 --values "$api_settings_values" --values "$mail_values" --set todoistImports.enabled=true
done
for rate in 1/second 2/h 100/day 30/min 010/minutes 999999/hour 000999999/hour 1/mmmmmmmmmmmmmmmm; do
    assert_api_settings dry-run "$rate" 5 --set-string "application.issueExportRateLimit=$rate"
done

for invalid_sweep in ON Off dryrun dry_run true enabled "" " on" "on "; do
    assert_invalid "unbound-image sweep mode '$invalid_sweep'" --set-string "application.unboundImageSweep=$invalid_sweep"
done
# Unquoted on and off are YAML booleans, which the schema refuses rather than
# rendering "true" or "false" for the API to refuse at startup.
for unquoted_sweep in on off; do
    printf 'application:\n  unboundImageSweep: %s\n' "$unquoted_sweep" >"$api_settings_values"
    assert_invalid "unquoted unbound-image sweep mode $unquoted_sweep" --values "$api_settings_values"
done
for invalid_rate in 0/hour 00/hour -1/hour 10 10/ /hour 10/week 10/1h ten/hour "10 /hour" "10/ hour" " 10/hour" "10/hour " 10/hour/1 1.5/hour "" 1000000/hour 0000999999/hour 1/mmmmmmmmmmmmmmmmm; do
    assert_invalid "work item export rate '$invalid_rate'" --set-string "application.issueExportRateLimit=$invalid_rate"
done

# The per-address rates. A values file without them, as `helm upgrade
# --reuse-values` keeps from an older chart, renders "", the API's default.
for address_rate in application.anonRateLimit:ANON_RATE_LIMIT application.instanceRateLimit:INSTANCE_RATE_LIMIT; do
    rate_key="${address_rate%%:*}"
    rate_name="${address_rate##*:}"
    for rate in 600/minute "" null; do
        rate_flag=--set-string
        [[ "$rate" != null ]] || rate_flag=--set
        helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
            "$rate_flag" "$rate_key=$rate" >"$tmp_dir/address-rate.yaml"
        assert_present "^  ${rate_name}: \"${rate#null}\"$" "$tmp_dir/address-rate.yaml" "$rate_name must render for $rate_key=$rate"
    done
    for invalid_rate in 0/minute 10 10/week " 10/minute" unlimited; do
        assert_invalid "$rate_key '$invalid_rate'" --set-string "$rate_key=$invalid_rate"
    done
done

# Worker processes. Empty, also for a values file without the value, leaves the
# number to docker-entrypoint-worker.sh. Each worker gets only its own setting.
assert_worker_concurrency() {
    local expected_worker="$1" expected_mail="$2" expected_external="$3"
    shift 3
    local render="$tmp_dir/worker-concurrency.yaml"
    local setting

    helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" "$@" >"$render"
    for setting in "CELERY_WORKER_CONCURRENCY=$expected_worker" "EMAIL_WORKER_CONCURRENCY=$expected_mail" "EXTERNAL_WORKER_CONCURRENCY=$expected_external"; do
        [[ "$(grep -A1 -E "^[[:space:]]+- name: ${setting%%=*}$" "$render" | sed -nE 's/^[[:space:]]+value: "(.*)"$/\1/p' | tr '\n' '|')" == "${setting#*=}|" ]] ||
            fail "${setting%%=*} must render once as '${setting#*=}' with $*"
    done
}

mail_values=(--set mail.enabled=true --set mail.serviceAccount.create=true
    --set-string mail.ses.accountId=123456789012
    --set-string mail.ses.eventsQueueUrl=https://sqs.eu-west-1.amazonaws.com/123456789012/hangar
    --set-string mail.ses.eventsTopicArn=arn:aws:sns:eu-west-1:123456789012:hangar)
assert_worker_concurrency "" "" "" "${mail_values[@]}"
assert_worker_concurrency "" "" "" "${mail_values[@]}" --set worker.concurrency=null --set mail.worker.concurrency=null --set externalWorker.concurrency=null
assert_worker_concurrency 8 3 5 "${mail_values[@]}" --set worker.concurrency=8 --set mail.worker.concurrency=3 --set externalWorker.concurrency=5
assert_worker_concurrency 64 64 64 "${mail_values[@]}" --set worker.concurrency=64 --set mail.worker.concurrency=64 --set externalWorker.concurrency=64

# Every rate the API reads is capped at a count of 999999 (_rate_setting): a
# larger count would all but switch the throttle off, and one past Python's
# 4300-digit integer limit stopped the API with a ValueError at import.
huge_count="$(printf '9%.0s' {1..5000})"
helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" \
    --set-string application.apiKeyRateLimit=999999/minute \
    --set-string todoistImports.previewUserRate=999999/minute \
    --set-string googleCalendarCapacity.limits.userRate=999999/minute >/dev/null
for rate_key in application.apiKeyRateLimit application.anonRateLimit application.instanceRateLimit application.issueExportRateLimit todoistImports.previewUserRate googleCalendarCapacity.limits.userRate; do
    for oversized_rate in 1000000/minute 9999999/minute "${huge_count}/minute"; do
        assert_invalid "$rate_key with a ${#oversized_rate}-character rate" --set-string "$rate_key=$oversized_rate"
    done
done

# contentSecurityPolicy.spaceFrameAncestors reaches only the space container,
# unchanged. The schema accepts 'self', 'none' alone, or https origins
# separated by single spaces; the space server applies the same grammar and
# falls back to 'self' for anything else.
assert_space_frame_ancestors() {
    local expected="$1"
    shift
    local render="$tmp_dir/space-frame-ancestors.yaml"
    local values

    helm template hangar "$chart_dir" --namespace hangar --kube-version "$kube_version" "$@" >"$render"
    values="$(grep -A1 -E '^[[:space:]]+- name: HANGAR_SPACE_FRAME_ANCESTORS$' "$render" | sed -nE 's/^[[:space:]]+value: (.*)$/\1/p')"
    [[ "$values" == "$expected" ]] ||
        fail "HANGAR_SPACE_FRAME_ANCESTORS must render once as $expected, got: ${values//$'\n'/ | }"
}

assert_space_frame_ancestors "\"'self'\""
assert_space_frame_ancestors "\"'none'\"" --set-string "contentSecurityPolicy.spaceFrameAncestors='none'"
assert_space_frame_ancestors "\"'self' https://intranet.example.com https://*.example.org:8443\"" \
    --set-string "contentSecurityPolicy.spaceFrameAncestors='self' https://intranet.example.com https://*.example.org:8443"
assert_space_frame_ancestors "\"https://intranet.example.com:65535 https://intranet.example.com:1\"" \
    --set-string "contentSecurityPolicy.spaceFrameAncestors=https://intranet.example.com:65535 https://intranet.example.com:1"

# Each value is a YAML double-quoted scalar, so commas and escapes survive.
assert_invalid_space_frame_ancestors() {
    local value="$1"
    local file="$tmp_dir/space-frame-ancestors-values.yaml"

    printf 'contentSecurityPolicy:\n  spaceFrameAncestors: %s\n' "$value" >"$file"
    assert_invalid "space frame ancestors $value" --values "$file"
}

for invalid_frame_ancestors in \
    "\"'self'; script-src *\"" \
    "\"https://a.example.com, https://b.example.com\"" \
    "\"'self'\\r\\nX-Injected: 1\"" \
    "\"'self'\\tX\"" \
    "\"'unsafe-inline'\"" \
    "\"\\\"self\\\"\"" \
    "\"'SELF'\"" \
    "\"http://a.example.com\"" \
    "\"https://a.example.com/embed\"" \
    "\"https://a.example.com:0\"" \
    "\"https://a.example.com:65536\"" \
    "\"https://a.example.com:99999\"" \
    "\"https://*.com\"" \
    "\"*\"" \
    "\"'none' 'self'\"" \
    "\" 'self'\""; do
    assert_invalid_space_frame_ancestors "$invalid_frame_ancestors"
done
valkey_probe_auth_uses="$(grep -Ec '^[[:space:]]+- VALKEYCLI_AUTH="\$VALKEY_PASSWORD" valkey-cli --no-auth-warning --user hangar -h$' "$evaluation_render")"
valkey_probe_loopback_uses="$(grep -Ec '^[[:space:]]+127\.0\.0\.1 -p 6379 ping \| grep -qx PONG$' "$evaluation_render")"
[[ "$valkey_probe_auth_uses" -eq 3 && "$valkey_probe_loopback_uses" -eq 3 ]] || fail "every evaluation Valkey probe must authenticate over loopback"
assert_absent 'valkey-cli[^[:cntrl:]]*REDIS_URL' "$evaluation_render" "evaluation Valkey probes must not expose or route through REDIS_URL"
assert_absent '^kind: Secret$' "$evaluation_render" "charts must not generate credential Secrets"
assert_present '^  name: hangar-hangar-internal-api$' "$evaluation_render" "internal API network policy did not render"

assert_invalid "unknown deployment profile" --set-string deploymentProfile=invalid
assert_invalid "production with evaluation dependencies" --set evaluation.enabled=true
assert_invalid "evaluation without bundled dependencies" --set-string deploymentProfile=evaluation
assert_invalid "evaluation bucket colliding with the API route" \
    --set-string deploymentProfile=evaluation \
    --set evaluation.enabled=true \
    --set-string externalServices.objectStorage.bucket=api
assert_invalid "object-storage bucket containing a path separator" \
    --set-string externalServices.objectStorage.bucket=hangar/uploads
assert_invalid "import bucket containing a path separator" \
    --set-string externalServices.objectStorage.importBucket=hangar/imports
assert_invalid "HTTP production origin" --set-string publicUrl.scheme=http
assert_invalid "HTTP production object storage" --set-string externalServices.objectStorage.endpoint=http://s3.example.com
assert_invalid "HTTP production public object storage" --set-string externalServices.objectStorage.publicEndpoint=http://s3.example.com
assert_invalid "HTTP telemetry collector" --set-string observability.otlpEndpoint=http://otel.example.com
assert_invalid "PDF asset allowlist containing a URL" --set-string 'live.pdfAssetAllowedHosts[0]=http://storage.internal'
assert_invalid "Live shutdown deadline below 3 s" --set live.shutdownTimeoutSeconds=2
assert_invalid "Live shutdown deadline above 300 s" --set live.shutdownTimeoutSeconds=301
assert_invalid "Live shutdown deadline not below the termination grace period" \
    --set live.shutdownTimeoutSeconds=59
assert_invalid "disabled network policy" --set networkPolicy.enabled=false
assert_invalid "unknown ingress-controller preset" --set-string networkPolicy.ingressController.preset=unknown
assert_invalid "Gateway API with NGINX network-policy preset" --set gateway.enabled=true
assert_invalid "custom ingress-controller preset without selectors" --set-string networkPolicy.ingressController.preset=custom
assert_invalid "partial Envoy label override without selecting a preset" \
    --set-string 'networkPolicy.ingressController.podSelector.matchLabels.gateway\.envoyproxy\.io/owning-gateway-name=public-mtls'
assert_invalid "preset mixed with a custom selector" \
    --set-string networkPolicy.ingressController.preset=envoyGateway \
    --set-string networkPolicy.ingressController.podSelector.matchLabels.app=envoy
assert_invalid "multiple API replicas" --set api.replicas=2
assert_invalid "zero API workers" --set api.gunicornWorkers=0
assert_invalid "negative API database pool size" --set api.databasePoolSize=-1
for concurrency_key in worker.concurrency mail.worker.concurrency externalWorker.concurrency; do
    for invalid_concurrency in 0 -1 65 1000000 2.5 four; do
        assert_invalid "$concurrency_key '$invalid_concurrency'" "${mail_values[@]}" --set "$concurrency_key=$invalid_concurrency"
    done
done
assert_invalid "invalid Todoist preview rate" --set-string todoistImports.previewUserRate=unlimited
assert_invalid "zero Todoist active-user limit" --set todoistImports.maxActivePerUser=0
assert_invalid "excessive Todoist import worker concurrency" --set todoistImports.worker.concurrency=33
assert_invalid "multiple beat workers" --set beatWorker.replicas=2
assert_invalid "zero upload limit" --set application.fileSizeLimit=0
assert_invalid "negative proxy hop count" --set application.numProxies=-1
assert_invalid "excessive proxy hop count" --set application.numProxies=11
assert_invalid "non-integer proxy hop count" --set-string application.numProxies=one
assert_invalid "short migrator database wait" --set migrator.databaseWaitSeconds=29
assert_invalid "migrator wait exceeding Job deadline" --set migrator.activeDeadlineSeconds=300 --set migrator.databaseWaitSeconds=300
assert_invalid "reserved Pod label override" --set-string global.podLabels.app\\.kubernetes\\.io/component=attacker
assert_invalid "mutable evaluation image" --set-string evaluation-postgresql.image.tag=18.4
assert_invalid "mutable evaluation object-storage image" --set-string evaluationObjectStorage.image.tag=4.48
assert_invalid "evaluation RBAC" --set evaluation-rabbitmq.rbac.create=true
assert_invalid "disabled RabbitMQ Celery compatibility" --set-string evaluation-rabbitmq.customConfig=
assert_invalid "evaluation service-account creation" --set evaluation-postgresql.serviceAccount.create=true
assert_invalid "unreviewed evaluation object-storage repository" --set-string evaluationObjectStorage.image.repository=example.invalid/object-store

helm package "$chart_dir" --dependency-update=false --destination "$tmp_dir" >/dev/null
echo "render-policy: production and evaluation renders passed"
