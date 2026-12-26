#!/bin/bash

set -euo pipefail

source "$(dirname "$0")/docker-entrypoint-common.sh"

# Celery alone starts one process per core of the host. An empty setting means
# one per core this container may use, up to a ceiling: nproc follows a cpuset
# but not a CPU quota. A set value is used as given.
worker_concurrency() {
    local name="$1" ceiling="$2"
    local value="${!name:-}"

    if [ -z "$value" ]; then
        value="$(nproc)"
        [ "$value" -le "$ceiling" ] || value="$ceiling"
    fi
    validate_positive_integer "$value" "$name"
    echo "$value"
}

# Settled before the waits, so a wrong value stops the start at once.
if [ "${HANGAR_WORKER_QUEUE:-default}" = "email" ]; then
    concurrency="$(worker_concurrency EMAIL_WORKER_CONCURRENCY 2)"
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
if [ "${HANGAR_WORKER_QUEUE:-default}" = "imports" ]; then
    exec celery -A plane worker -l info -Q imports -n imports@%h \
        --concurrency="${TODOIST_IMPORT_WORKER_CONCURRENCY:-2}" \
        --prefetch-multiplier="${TODOIST_IMPORT_WORKER_PREFETCH_MULTIPLIER:-1}"
fi
exec celery -A plane worker -l info -Q celery --concurrency="$concurrency"
