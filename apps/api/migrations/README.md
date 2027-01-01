# SCREED API Database Migrations

Alembic migrations live in apps/api/migrations and are executed from apps/api.

- Use DATABASE_DIRECT_URL for Neon schema changes.
- DATABASE_URL is the runtime pooled connection string.
- A local PostgreSQL DATABASE_URL can be used when no direct URL is configured.
- Apply schema changes through version-controlled Alembic revisions.
- Test upgrades and downgrades against disposable databases.
- Never include production data or credentials in migration files.

Commands from apps/api:

- alembic upgrade head
- alembic current
- alembic history
- alembic downgrade -1 (disposable databases only, never production)

The first revision creates sources, source_runs, companies, jobs and job_sources. `0002_ingestion_framework` adds source authorization/health/sync state, run telemetry, `source_run_rejections` and listing provenance columns (additive only). All later ones are listed in `docs/DATABASE.md`.
