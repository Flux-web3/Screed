# SCREED System Architecture

## Architecture rule
Start with a modular monolith and a separately deployed background worker. Do not introduce microservices, Redis, a vector database or a separate search service before a measured requirement justifies them.

## Components

### Web application
Next.js + React. Serves the public job-search website and Telegram Mini App. The browser calls the backend API; it must not connect directly to PostgreSQL.

### Backend API
Python + FastAPI. Owns authentication/authorization, search, job details, preferences, saved searches, saved jobs, applications and admin endpoints. Long-running work is enqueued, not executed inside user-facing HTTP requests.

### Background worker
Separate Python process for source fetches, normalization, validation, deduplication, batch upserts, stale-listing checks, preference matching and Telegram notification delivery.

### Database
PostgreSQL. Neon is the initial hosting target. Keep provider-specific connection settings at the infrastructure boundary and migrations portable.

### Telegram
Telegram Bot API for commands, alerts and digests. The Mini App is the same web frontend. Telegram Mini App initialization data must be validated server-side using the official procedure.

### Hosting
Render is the proposed initial hosting platform:
- Web/API service.
- Separate background worker service.
- Shared external PostgreSQL database.

## Data flow
\`\`\`mermaid
flowchart TD
  S[Approved job sources] --> C[Source connectors]
  C --> N[Normalize and validate]
  N --> D[Deduplicate and upsert]
  D --> DB[(PostgreSQL catalogue)]
  DB --> M[Saved-search matching]
  M --> Q[Notification outbox]
  Q --> W[Telegram delivery worker]
  W --> T[Telegram bot]
  U[Website / Telegram Mini App] --> API[FastAPI]
  T --> API
  API --> DB
\`\`\`

## Workload separation
- User requests are short, bounded API operations.
- Source network requests happen outside database transactions.
- Ingestion writes are batched.
- Notification delivery is asynchronous and retryable.
- Public catalogue reads may be cached; private user data must never be shared across users through cache keys.
- Liveness endpoints must not query the database just to prove the web process is alive.

## Scalability
Scale API and worker independently. Measure query plans, compute use, storage, egress, source reliability and delivery backlog before increasing infrastructure complexity.
