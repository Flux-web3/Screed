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

## Untrusted source data
- Treat job descriptions and source payloads as untrusted.
- Sanitize rendered content and validate outbound URLs.
- Restrict crawler targets to approved domains where possible.
- Prevent SSRF and access to internal/private network destinations.
- Cap field sizes and validate types before persistence.

Implemented in Build 2: every candidate is validated by `JobCandidate` (lengths, http(s)-only URLs, ISO codes, salary consistency, timezone-aware dates); pages and responses are size-capped; `HttpJsonClient` supports a per-connector host allowlist enforced on redirects and https-only when set; error messages and run summaries never include URL query strings (where provider keys often live) and are truncated; raw payloads are stored only when the source policy permits (`store_raw_payload`); fixture (synthetic) sources are refused in production by default. Rendering-time sanitization of descriptions is still required when job pages are built.

## Data protection
- Define privacy notice, retention rules, user export and deletion workflow before public launch.
- Keep user application notes private.
- Minimize retained source payloads and candidate personal data.
- Use TLS for external service connections.
- Maintain backups and test restoration.

## Public repository
This repository is intentionally public. Public visibility does not mean secrets or user data may be committed. No open-source license has been selected; do not assume third parties have a license to reuse the project.
