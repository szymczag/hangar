# Running the API Test Suite

This guide covers running the Django/pytest suite for `apps/api` inside Docker via `docker-compose-test.yml` at the repo root. The compose file boots an isolated stack — Postgres, Valkey (Redis), RabbitMQ, SeaweedFS (S3-compatible object storage) — with tmpfs-backed data dirs, so every run begins from a clean slate and a single teardown command removes everything.

For background on the test layout, markers, and fixtures, see [`TESTING_GUIDE.md`](../plane/tests/TESTING_GUIDE.md) and [`README.md`](../plane/tests/README.md).

## Prerequisites

- Docker and Docker Compose v2 (`docker compose ...`)
- Env files generated via the setup script:

  ```bash
  ./setup.sh
  ```

  This copies `apps/api/.env.example` → `apps/api/.env` (along with the other app env files). The compose file reads `apps/api/.env`, so this step must run **before** the first `docker compose` invocation.

## Running the suite

All commands are run from the repo root.

### Full suite

```bash
docker compose -f docker-compose-test.yml run --rm --build api-tests pytest
```

- `--build` rebuilds the `api-tests` image when `Dockerfile.dev`, `pyproject.toml` or `uv.lock` change. Dependency changes also work without a rebuild: the entrypoint runs `uv sync --locked --inexact` against the mounted `uv.lock` before every run.
- `--rm` removes the one-shot test container after pytest exits.
- Compose propagates the one-shot container's exit code, so failures are reported correctly in CI without waiting for long-lived dependency services to stop.

### Filtered runs

Use `docker compose run` to override the default `pytest` command. Anything you pass after the service name replaces that command, so start it with `pytest`.

```bash
# Only unit tests (marker defined in pytest.ini)
docker compose -f docker-compose-test.yml run --rm --build api-tests pytest -m unit

# A single directory, filtered by name
docker compose -f docker-compose-test.yml run --rm --build api-tests \
  pytest plane/tests/unit -k "test_workspace"

# Single file with verbose output
docker compose -f docker-compose-test.yml run --rm --build api-tests \
  pytest plane/tests/unit/models/test_workspace_model.py -vv
```

The available markers (`unit`, `contract`, `smoke`, `slow`, and the fork's `runner_migrations`, `todoist_migrations` and `storage`) are declared in `apps/api/pytest.ini`.

### Parallel runs

CI runs the main suite on four pytest-xdist workers:

```bash
docker compose -f docker-compose-test.yml run --rm --build \
  -e AWS_S3_ENDPOINT_URL=http://storage.invalid:9000 \
  api-tests pytest -n 4 --dist loadfile -m "not storage" \
  --ignore=plane/tests/contract/app/test_todoist_import_app.py \
  --ignore=plane/tests/unit/ext/test_import_storage.py \
  --ignore=plane/tests/unit/ext/test_todoist_import_execution.py \
  --ignore=plane/tests/unit/ext/test_todoist_import_tasks.py
```

and the tests marked `storage` in a separate job, against the stack's MinIO:

```bash
docker compose -f docker-compose-test.yml run --rm --build api-tests \
  pytest -m storage
```

- `--dist loadfile` keeps each module's tests, and its module- and class-scoped fixtures, on one worker.
- `--reuse-db` (set in `pytest.ini`) keeps one test database per worker (`test_<db>_gw0`, `test_<db>_gw1`, ...). A serial run uses `test_<db>`.
- Each worker `gwN` also gets Redis database N + 1 (`plane/settings/test.py`), so cache clears and rate-limit counters stay inside one worker. Valkey has 16 databases, so at most 15 workers: a higher `-n` stops at start-up with `ImproperlyConfigured`.
- Test ids must be identical in every worker. Do not compute a `parametrize` value with `uuid4()`, random data or the time at collection; xdist stops with "Different tests were collected".
- A test that talks to a real object store must carry the `storage` mark and write under its own key prefix (the `object_store` fixture in `plane/tests/integration/conftest.py`); every other test mocks `S3Storage` or `boto3`. Workers share one bucket.
- The main run points `AWS_S3_ENDPOINT_URL` at `storage.invalid`, a name that never resolves, so an unmarked test that reaches real storage fails instead of quietly using MinIO.
- The four Todoist importer modules are ignored here because CI runs each as its own job, with the same `storage.invalid` endpoint and `-m "not storage"`.

### Migration-backed security invariants

The default suite uses `--nomigrations` for speed. Runner's additive upgrade path
and the Runner and Todoist importer PostgreSQL constraints and append-only audit
triggers must also be tested against the real migration chain:

```bash
docker compose -f docker-compose-test.yml run --rm --build api-tests \
  pytest --migrations --create-db \
  -m "runner_migrations or todoist_migrations" \
  plane/tests/contract/app/test_runner_installation_app.py \
  plane/tests/unit/ext/test_todoist_import_tasks.py
```

Run this command from a clean test stack. CI executes it in a dedicated job so
database-enforced security properties cannot silently turn into skipped tests.

### Teardown

```bash
docker compose -f docker-compose-test.yml down -v
```

`down` removes the containers and the `test_env` network; `-v` also removes the anonymous volumes the service images create. Because the data directories are tmpfs, no host state survives a teardown — every run starts clean. Run this between unrelated test sessions to free Docker resources.

## How it works

| Service      | Image                                                    | Purpose                                 |
| ------------ | -------------------------------------------------------- | --------------------------------------- |
| `test-db`    | `docker.io/library/postgres:15.7-alpine`                 | Application database                    |
| `test-redis` | `docker.io/valkey/valkey:7.2.11-alpine`                  | Cache / Celery broker                   |
| `test-mq`    | `docker.io/library/rabbitmq:3.13.6-management-alpine`    | Task queue                              |
| `test-minio` | `docker.io/chrislusf/seaweedfs:4.48` (SeaweedFS, `mini`) | S3-compatible object storage            |
| `api-tests`  | built from `apps/api/Dockerfile.dev`                     | `uv sync`s the locked deps, runs pytest |

Image references are fully qualified, so Podman pulls them without an
`unqualified-search-registries` entry. The `test-minio` service keeps its
historical name and port (`test-minio:9000`) but runs SeaweedFS; MinIO no longer
publishes community images.

All four dependencies expose health checks; `api-tests` waits for `service_healthy` on each via `depends_on`, so pytest only starts once the stack is ready.

Test-time env overrides live in the compose file itself (`DJANGO_SETTINGS_MODULE=plane.settings.test`, `POSTGRES_HOST=test-db`, `DATABASE_URL` pointing at `test-db`, `REDIS_HOST=test-redis`, `REDIS_URL=redis://test-redis:6379/`, `RABBITMQ_HOST=test-mq`, `AWS_S3_ENDPOINT_URL=http://test-minio:9000`, a placeholder `EMAIL_HOST=test-smtp.invalid` for the magic-link tests, and raised `AUTHENTICATION_RATE_LIMIT` / `API_KEY_RATE_LIMIT` so the single-IP suite does not trip the throttles). Everything else is inherited from `apps/api/.env`.

## Troubleshooting

- **`./apps/api/.env: no such file or directory`** — run `./setup.sh` from the repo root.
- **Port already in use** — none of the test services publish host ports; if you see this it's coming from a different compose stack. Stop the local stack (`docker compose -f docker-compose-local.yml down`).
- **Stale image after `Dockerfile.dev` changes** — rebuild explicitly: `docker compose -f docker-compose-test.yml build --no-cache api-tests`.
- **Object storage bucket missing** — `test-minio` creates the buckets named by `AWS_S3_BUCKET_NAME` (default `uploads`) and `IMPORT_S3_BUCKET_NAME` (default `uploads-imports`) at startup. Change the value in `apps/api/.env` and re-run.
- **Podman: `test-db` exits with `invalid character in extension owner`** — podman-compose 1.3 does not expand `${VAR:-default}` for a variable that is also defined in an `env_file`, so Postgres receives the literal `${POSTGRES_USER:-plane}` (object storage gets literal credentials the same way). Export the values before running the stack, taking the object-storage pair that `./setup.sh` generated in `apps/api/.env`:

  ```bash
  export POSTGRES_USER=plane POSTGRES_PASSWORD=plane POSTGRES_DB=plane \
         AWS_S3_BUCKET_NAME=uploads IMPORT_S3_BUCKET_NAME=uploads-imports
  export $(grep -E '^AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY)=' apps/api/.env | tr -d '"')
  ```

  Docker Compose expands them without this.

- **Database state leaking between runs** — confirm you ran `down -v` (not just `down`). The tmpfs mounts are torn down with the container; `-v` also clears the anonymous volumes the images create.
