# Render Deployment

Render is the proposed initial hosting platform. The Blueprint is
[`render.yaml`](../../render.yaml) at the repository root, and the full procedure
(environment contract, migrations, worker options, health checks, free-tier
limits, rollback) is in [`docs/DEPLOYMENT.md`](../../docs/DEPLOYMENT.md).

Status: **prepared, not applied.** Nothing has been deployed, and applying the
Blueprint needs the owner's explicit authorization.

- `screed-api` and `screed-web` are free web services.
- The background worker is not in the Blueprint, because Render background
  workers are paid. Choosing between that and a free alternative is an owner
  decision.
- Keep environment variables and secrets in Render's environment configuration.
  Never commit credentials.
- Render's health check uses `/health/live`, which does not query Neon.
  `/health/ready` is checked after each deploy.
