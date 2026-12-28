#!/bin/bash

set -euo pipefail

source "$(dirname "$0")/docker-entrypoint-common.sh"

wait_for_database
wait_for_migrations

export MACHINE_SIGNATURE="${MACHINE_SIGNATURE:-hangar-self-managed}"

# Register instance
python manage.py register_instance "$MACHINE_SIGNATURE"

# Load the configuration variable
python manage.py configure_instance

# Create the default bucket
python manage.py create_bucket

# Create the dedicated private import-source bucket
python manage.py create_import_bucket

# Remove cached responses, which the steps above can make stale. Everything else
# in Valkey stays: sign-in codes, limits, running logins (FORK.md row 330).
python manage.py clear_cache --responses

# Collect static files
python manage.py collectstatic --noinput

# Set only here, after the management commands: they and the Celery processes
# connect without a pool.
export DATABASE_POOL_SIZE="${API_DATABASE_POOL_SIZE:-20}"

# --preload loads the application once and forks the workers from it, so a
# replaced worker is back in a fraction of a second.
exec gunicorn -w "${GUNICORN_WORKERS:-2}" -k plane.gunicorn_worker.DrainingUvicornWorker plane.asgi:application --bind 0.0.0.0:"${PORT:-8000}" --preload --max-requests 10000 --max-requests-jitter 2000
