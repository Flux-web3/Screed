# Database Migrations

All schema changes must be version-controlled and repeatable against a fresh PostgreSQL database.

- Use migrations for schema changes; do not rely on manual dashboard edits.
- Keep migrations provider-portable where practical.
- Test apply and rollback/recovery expectations.
- Never include production data or secrets.
- Runtime uses a pooled database URL; migration commands may use a direct URL when required.

The migrations themselves are in `apps/api/migrations/versions/`; what each one does is in `docs/DATABASE.md`.
