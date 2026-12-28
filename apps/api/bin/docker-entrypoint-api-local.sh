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

exec python manage.py runserver 0.0.0.0:8000 --settings=plane.settings.local
