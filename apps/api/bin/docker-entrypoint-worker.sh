#!/bin/bash

set -euo pipefail

source "$(dirname "$0")/docker-entrypoint-common.sh"

# Celery alone starts one process per core of the host. An empty setting means
# one per core this container may use, or per cores_per_process of them, from a
# floor up to a ceiling: nproc follows a cpuset but not a CPU quota. A set value
# is used as given. Do not use --autoscale here: with Celery 5.5.3 its scale-down
# cuts off running tasks (FORK.md row 316).
worker_concurrency() {
    local name="$1" ceiling="$2" floor="${3:-1}" cores_per_process="${4:-1}"
    local value="${!name:-}"

    if [ -z "$value" ]; then
        value="$((($(nproc) + cores_per_process - 1) / cores_per_process))"
        [ "$value" -le "$ceiling" ] || value="$ceiling"
        [ "$value" -ge "$floor" ] || value="$floor"
    fi
    if [[ ! "$value" =~ ^[1-9][0-9]?$ ]] || [ "$value" -gt 64 ]; then
        echo "$name must be a whole number from 1 to 64, got: $value" >&2
        exit 64
    fi
    echo "$value"
}

# Settled before the waits, so a wrong value stops the start at once.
if [ "${HANGAR_WORKER_QUEUE:-default}" = "email" ]; then
    concurrency="$(worker_concurrency EMAIL_WORKER_CONCURRENCY 2)"
elif [ "${HANGAR_WORKER_QUEUE:-default}" = "external" ]; then
    # At least two: a long export must not hold up webhooks on a small host.
    concurrency="$(worker_concurrency EXTERNAL_WORKER_CONCURRENCY 4 2 2)"
elif [ "${HANGAR_WORKER_QUEUE:-default}" != "imports" ]; then
    concurrency="$(worker_concurrency CELERY_WORKER_CONCURRENCY 4)"
fi

wait_for_database
wait_for_migrations
# Run the processes. The dedicated mail worker is the only worker that needs
# SES/SQS permissions; the default worker intentionally excludes that queue.
if [ "${HANGAR_WORKER_QUEUE:-default}" = "email" ]; then
    exec celery -A plane worker -l info -Q email -n email@%h --concurrency="$concurrency"
fi
# Webhooks, exports and other slow tasks. A process takes the next one only when
# it is free, so that another replica can take it.
if [ "${HANGAR_WORKER_QUEUE:-default}" = "external" ]; then
    exec celery -A plane worker -l info -Q external,bulk -n external@%h \
        --concurrency="$concurrency" --prefetch-multiplier=1
fi
if [ "${HANGAR_WORKER_QUEUE:-default}" = "imports" ]; then
    exec celery -A plane worker -l info -Q imports -n imports@%h \
        --concurrency="${TODOIST_IMPORT_WORKER_CONCURRENCY:-2}" \
        --prefetch-multiplier="${TODOIST_IMPORT_WORKER_PREFETCH_MULTIPLIER:-1}"
fi
exec celery -A plane worker -l info -Q celery --concurrency="$concurrency"
