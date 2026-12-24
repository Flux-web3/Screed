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
- `GET /v1/jobs` — search and browse open jobs. Filters: `q` (web-search syntax: quotes, `-exclude`, `or`), `country` (ISO alpha-2, repeatable), `location`, `work_mode`, `seniority`, `employment_type`, `job_function`, `company_id`, `skill` (repeatable) + `skills_match=any|all`, `salary_min` + `currency`, `posted_within_days`, `include_stale`. `sort=relevance|recent|salary` (salary requires `currency`), `limit` ≤ 50, opaque `cursor`.
- `GET /v1/jobs/{id}` — details, enrichment with per-field provenance, all source listings with attribution, and the preferred `apply_url`.
- `GET /v1/companies`, `GET /v1/companies/{id}` — companies with open jobs.
- `GET /v1/sources` — public attribution for enabled sources.
- `/v1/admin/*` — operator endpoints; require `ADMIN_API_TOKEN` (see `docs/OPERATIONS.md`).

Every response flags synthetic fixture jobs with `is_synthetic`; in production they are not served at all.

### Accounts, preferences and matching (Batch 3)

Authenticated routes take `Authorization: Bearer <access_token>`; none accepts a user id. Errors are `{"detail": ..., "code": ...}` for auth failures (401 `invalid_credentials`, 403 `account_disabled` / `email_not_verified` / `wrong_password`, 400 `invalid_token`), 422 for validation, 404 for missing *or foreign* resources, 409 for conflicts, 429 with `Retry-After` when rate limited.

- `POST /v1/auth/register` (202, same response whether or not the email exists), `POST /v1/auth/login` → `{access_token, token_type, session_id, expires_at}`, `POST /v1/auth/logout`, `POST /v1/auth/logout-all`.
- `POST /v1/auth/password-reset/request` (202 always), `POST /v1/auth/password-reset/confirm`, `POST /v1/auth/email-verification/request`, `POST /v1/auth/email-verification/confirm`.
- `GET /v1/me`, `DELETE /v1/me` (body `{"password"}`, or `{"confirm": "DELETE"}` with a sign-in from the last 15 minutes when the account has no password), `GET /v1/me/sessions`, `DELETE /v1/me/sessions/{id}`, `POST /v1/me/password`, `GET|PATCH /v1/me/profile`, `GET /v1/me/export`.
- `GET|POST /v1/me/preferences`, `GET|PUT|DELETE /v1/me/preferences/{id}`, `POST .../{id}/reset|activate|deactivate|default`, `POST .../{id}/recalculate` (rate limited per user).
- `GET /v1/me/recommendations?preference_id=&sort=score|recent&category=&min_score=&limit=&cursor=` — current stored matches only, with `matching.status` (`current`, `stale`, `never_calculated`, `inactive`).
- `GET /v1/me/matches/{job_id}?preference_id=` — live evaluation with the full explanation, plus the stored record and whether it is current.
- `GET /v1/me/saved-jobs`, `GET|PUT|DELETE /v1/me/saved-jobs/{job_id}` (save and unsave are idempotent).
- `GET /v1/me/application-links`, `PUT /v1/me/application-links/{job_id}`: application links the user opened in the last 72 hours (`docs/APPLICATION_LINKS.md`).
- `POST /v1/admin/users/{id}/status` — operator disable/enable (admin token).

Example with the synthetic fixture catalogue (`screed-ingest run fixture_board_a`); the email domain is a reserved example domain:

```bash
curl -X POST localhost:8000/v1/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"a long example passphrase"}'
TOKEN=$(curl -s -X POST localhost:8000/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"a long example passphrase"}' | jq -r .access_token)
PREF=$(curl -s -X POST localhost:8000/v1/me/preferences -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Backend","criteria":{"titles":["Backend Engineer"],"required_skills":["python"],"work_modes":["remote"]}}' | jq -r .id)
curl -s -X POST localhost:8000/v1/me/preferences/$PREF/recalculate -H "Authorization: Bearer $TOKEN"
curl -s localhost:8000/v1/me/recommendations -H "Authorization: Bearer $TOKEN" | jq '.items[] | {title: .job.title, score, category, matched}'
```

Verification and reset emails are not sent: no email provider is configured, and the default mailer logs only the message kind.

### Telegram linking, alerts and history (Batch 4)

Tested against a mocked Telegram Bot API only; no real bot or webhook has been configured.

- `GET /v1/me/telegram` — `{configured, linked, linked_at, username, channel_status, pending_link_expires_at}`.
- `POST /v1/me/telegram/link` (201) → `{deep_link, code, expires_at}`; the deep link is `https://t.me/<TELEGRAM_BOT_USERNAME>?start=<code>`, valid 10 minutes, single use. 503 `telegram_unavailable` without a configured bot, 409 `already_linked`, 429 after 5 per hour.
- `DELETE /v1/me/telegram` (204) — unlink (409 when the account has no password, because Telegram is then its only sign-in); the account, preferences, saved jobs and history are kept; queued alerts are cancelled.
- `GET|PATCH /v1/me/notifications/settings` — `enabled`, `frequency` (`immediate|daily|weekly`), `min_score`, `max_per_day`, `quiet_hours_start`/`quiet_hours_end` (`HH:MM`, both or neither), `timezone` (IANA). `null` restores the server default; `defaults` lists fields using it. Enabling requires an active Telegram link (409 `no_active_channel`).
- `POST /v1/me/notifications/pause` `{"until": "<ISO time with zone>"}` (≤ 90 days), `POST /v1/me/notifications/resume`.
- `GET /v1/me/notifications?status=&unread=&limit=&cursor=` (newest first; `kind` is `new_match`, `job_reopened` or `job_updated`, with `changes` listing the changed facts for updates), `GET /v1/me/notifications/{id}` (eligibility decision and status transitions), `POST /v1/me/notifications/{id}/read` (idempotent).
- `POST /v1/telegram/webhook` — Telegram only (secret header); hidden from OpenAPI.
- Admin: `GET /v1/admin/notifications/health`, `GET /v1/admin/notifications/failed`, `POST /v1/admin/notifications/{id}/retry`.

Bot commands: `/start`, `/help`, `/settings`, `/alerts on|off`, `/pause [12h|3d]`, `/resume`, `/minscore N`, `/frequency …`, `/quiet HH:MM-HH:MM|off`, `/timezone Area/City`, `/recommendations`, `/top`, `/saved`, `/history`, `/unlink`.

`screed-telegram me|webhook-info|set-webhook <url>|delete-webhook` are operator commands against the live bot; see `docs/OPERATIONS.md` before running them.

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

## Background worker

```bash
screed-worker once     # run due tasks (ingestion, lifecycle, reclassify, recovery, prune, matching, notifications) and exit
screed-worker run      # long-running worker; SIGTERM-safe
screed-worker status
```

Schedules, retry behaviour and Neon idle behaviour are described in `docs/OPERATIONS.md`.

## Tests and checks

```bash
ruff check src tests migrations
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/screed_test pytest
```

- Unit tests (SQLite / no database) always run.
- PostgreSQL integration tests (`tests/test_*_postgres.py`: ingestion, search API, lifecycle and worker, accounts, matching, notifications and Telegram) migrate `DATABASE_URL` to head and **truncate catalogue, worker, account and notification tables** — point them only at a disposable database, never Neon production. Without a PostgreSQL URL they are skipped locally; CI sets `SCREED_REQUIRE_POSTGRES_TESTS=1` so they fail instead of skipping.
- CI enforces `ruff format --check` on Build 2 / Batch 2 modules. Build 1 files that were not otherwise changed predate format enforcement.
- CI also smoke-tests `screed-ingest`, `screed-worker` (second pass finds nothing due), the HTTP search API, and an HTTP account → preference → recalculation → recommendations → save → export → logout flow on a reset database, and checks that migrations 0004, 0005 and 0006 preserve existing data (`scripts/migration_probe_0004.py`, `scripts/migration_probe_0005.py`, `scripts/migration_probe_0006.py`).
- Telegram is never contacted by tests: a recording fake and `httpx.MockTransport` stand in for the Bot API; no token is needed.

## Design constraints

- API handlers must not hold database sessions during remote source fetches.
- Ingestion normalizes data outside transactions and writes in batches.
- Runtime database access must use the pooled URL.
- Liveness checks must remain stateless.
