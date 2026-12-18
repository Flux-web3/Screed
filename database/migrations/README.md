# Database Migrations

All schema changes must be version-controlled and repeatable against a fresh PostgreSQL database.

- Use migrations for schema changes; do not rely on manual dashboard edits.
- Keep migrations provider-portable where practical.
- Test apply and rollback/recovery expectations.
- Never include production data or secrets.
- Runtime uses a pooled database URL; migration commands may use a direct URL when required.

Initial schema work begins in Build 1.
