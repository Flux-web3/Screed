# SCREED API Database Migrations

Alembic migrations live in apps/api/migrations and are executed from apps/api.

- Use DATABASE_DIRECT_URL for Neon schema changes.
- DATABASE_URL is the runtime pooled connection string.
- A local PostgreSQL DATABASE_URL can be used when no direct URL is configured.
- Apply schema changes through version-controlled Alembic revisions.
- Test upgrades and downgrades against disposable databases.
- Never include production data or credentials in migration files.

Numbering: each file is `<number>_<name>.py` (four digits, an optional letter as in
`0016a`), its `revision` is the file name without `.py`, and it revises the current
head. Two branches that take the same number both pass alone and give Alembic two
heads once merged, so CI (`scripts/check_migration_numbers.py`, in "Foundation
integrity") fails a pull request whose merge with main breaks this. The branch that
merges second takes the next free number and revises the new head.

Commands from apps/api:

- alembic upgrade head
- alembic current
- alembic history
- alembic downgrade -1

The first revision creates sources, source_runs, companies, jobs and job_sources. `0002_ingestion_framework` adds source authorization/health/sync state, run telemetry, `source_run_rejections` and listing provenance columns (additive only).
