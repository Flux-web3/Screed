# SCREED Security and Privacy Requirements

## Secrets
- Keep Neon URLs, Telegram tokens, source API keys and signing secrets in server-side environment configuration.
- Commit placeholders only in .env.example.
- Never commit .env, private exports, user data, credentials or production logs.
- Rotate credentials after suspected exposure.

## Authentication and authorization
- Validate Telegram Mini App initialization data server-side using Telegram's official verification procedure and freshness checks.
- Authorize every user-owned resource at the API boundary.
- Test cross-user access denial for preferences, saved searches, bookmarks and application records.
- Keep admin operations authenticated and role-restricted.
- Never expose privileged database credentials to the browser.

Implemented in Batch 2 (interim, until accounts and roles exist): `/v1/admin/*` requires `Authorization: Bearer <ADMIN_API_TOKEN>`, compared in constant time. When `ADMIN_API_TOKEN` is unset the admin routes answer 404, so they are off by default. The token is a single shared operator secret — replace it with per-user roles when authentication lands, and rotate it on any suspected exposure. Admin responses contain operational data only (run counters, error codes, truncated summaries without URL query strings), never credentials.

## Untrusted source data
- Treat job descriptions and source payloads as untrusted.
- Sanitize rendered content and validate outbound URLs.
- Restrict crawler targets to approved domains where possible.
- Prevent SSRF and access to internal/private network destinations.
- Cap field sizes and validate types before persistence.

Implemented in Build 2: every candidate is validated by `JobCandidate` (lengths, http(s)-only URLs, ISO codes, salary consistency, timezone-aware dates); pages and responses are size-capped; `HttpJsonClient` supports a per-connector host allowlist enforced on redirects and https-only when set; error messages and run summaries never include URL query strings (where provider keys often live) and are truncated; raw payloads are stored only when the source policy permits (`store_raw_payload`); fixture (synthetic) sources are refused in production by default. Rendering-time sanitization of descriptions is still required when job pages are built.

## Public API abuse protection (Batch 2)
- Per-client token-bucket rate limit on `/v1/*` (`API_RATE_LIMIT_PER_MINUTE`, default 120; 429 with `Retry-After`). State is **in-process**: with N instances the effective limit is up to N×. Memory is bounded (oldest buckets are dropped under a flood of distinct keys).
- Client IP comes from the socket unless `API_TRUST_PROXY_HEADERS=true`; then the *rightmost* `X-Forwarded-For` entry (the one appended by the single trusted proxy) is used, never the client-supplied leftmost entries. Enable only behind exactly one trusted proxy.
- Every request's database work runs in one read transaction with `statement_timeout` (`API_STATEMENT_TIMEOUT_MS`, default 5000) set via transaction-local `set_config`, safe behind PgBouncer.
- Inputs are bounded: query ≤ 200 chars, ≤ 20 values per list filter, page size ≤ 50, offsets ≤ 1000, cursors ≤ 500 chars and bound to their sort order; unknown enum values are rejected (422). User text reaches SQL only as bound parameters (`websearch_to_tsquery`, escaped `ILIKE`).
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: strict-origin-when-cross-origin`. CORS is off unless `CORS_ALLOWED_ORIGINS` lists origins, and then allows `GET` only.
- Synthetic fixture jobs, companies-only-with-synthetic-jobs and fixture sources are never served when fixtures are not allowed (production).

## Data protection
- Define privacy notice, retention rules, user export and deletion workflow before public launch.
- Keep user application notes private.
- Minimize retained source payloads and candidate personal data.
- Use TLS for external service connections.
- Maintain backups and test restoration.

## Public repository
This repository is intentionally public. Public visibility does not mean secrets or user data may be committed. No open-source license has been selected; do not assume third parties have a license to reuse the project.
