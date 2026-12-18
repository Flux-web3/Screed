# Render Deployment

Render is the proposed initial hosting platform.

Expected services:
- Web/API service (deployment shape to be finalized).
- Separate background worker service.

Keep environment variables and secrets in Render's environment configuration. Do not commit credentials. Avoid health checks that query Neon just to prove a process is alive. Final service configuration and deployment manifests are established during deployment work.
