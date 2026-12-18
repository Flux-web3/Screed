# SCREED API

FastAPI backend for the SCREED job-discovery platform.

## Requirements
- Python 3.11 or newer.
- PostgreSQL for migration and integration validation.
- Neon PostgreSQL for remote development (optional for starting the API and using `/health/live`).

## Local setup

Run from `apps/api`:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -e ".[dev]"
cp ../../.env.example .env
uvicorn screed_api.main:app --reload --port 8000
```

The API process can start and serve `/health/live` without a database URL. Database connections are created lazily, on the first database-dependent operation.

## Endpoints

- `GET /health/live` — process liveness only; never connects to PostgreSQL.
- `GET /` — API service metadata.
- `/docs` — local OpenAPI documentation.

There is intentionally no automatic database ping on startup or liveness checks. A future protected dependency diagnostic may explicitly check the database, but it must be invoked intentionally because it wakes Neon.

## Neon connection configuration

- `DATABASE_URL` is the runtime URL. Use the pooled Neon connection string (PgBouncer endpoint) and keep it server-side.
- `DATABASE_DIRECT_URL` is used by Alembic for schema changes. Use Neon's direct connection string.
- Both should use TLS (`sslmode=require`).
- Do not commit real URLs or credentials.

The SQLAlchemy engine is initialized only when the first database session is requested. The default PostgreSQL pool is bounded (2 persistent connections, no overflow), with no pre-ping query and no background keepalive. Psycopg automatic prepared statements are disabled for compatibility with transaction pooling.

## Migrations

Run from `apps/api`:

```bash
alembic upgrade head
alembic current
alembic history
```

Use `DATABASE_DIRECT_URL` for migrations. The migration environment falls back to `DATABASE_URL` only when a direct URL is not configured, which is useful for local PostgreSQL development. Prefer a direct Neon URL for migrations.

## Ingestion

The source connector framework lives in `src/screed_api/ingestion/` (contract, registry, pipeline, persistence, run lifecycle, fixture connectors). Run a source manually:

```bash
screed-ingest list
screed-ingest run fixture_board_a
```

See `docs/SOURCES.md` for the connector contract and authorization rules and `docs/OPERATIONS.md` for run statuses.

## Tests and checks

```bash
ruff check src tests migrations
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/screed_test pytest
```

- Unit tests (SQLite / no database) always run.
- PostgreSQL integration tests (`tests/test_ingestion_postgres.py`) migrate `DATABASE_URL` to head and **truncate catalogue tables** — point them only at a disposable database, never Neon production. Without a PostgreSQL URL they are skipped locally; CI sets `SCREED_REQUIRE_POSTGRES_TESTS=1` so they fail instead of skipping.
- CI enforces `ruff format --check` on Build 2 modules. Build 1 files predate format enforcement and are unchanged.

## Design constraints

- API handlers must not hold database sessions during remote source fetches.
- Ingestion normalizes data outside transactions and writes in batches.
- Runtime database access must use the pooled URL.
- Liveness checks must remain stateless.
