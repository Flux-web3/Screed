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

### Accounts and sessions (Batch 3)
- Passwords: Argon2id via `argon2-cffi`; policy = 12–128 characters, not blank, must not contain the email. Never logged, never returned, never in exports.
- Session tokens (`scr_s_…`) and one-time tokens (`scr_t_…`) are 256-bit random values; only SHA-256 digests are stored. Sessions expire (absolute 720 h, idle 168 h), are revocable individually, per user (`logout-all`) and automatically on password change/reset and account disable; at most 20 live sessions per user.
- Enumeration protection: identical 202 responses for registration and reset requests whether or not the account exists; identical 401 for unknown account, wrong password and lockout, with dummy-hash verification for comparable timing. Disabled and unverified accounts get 403 only *after* the correct password is presented.
- Brute force: account lockout after `AUTH_MAX_FAILED_LOGINS` (10) failures for `AUTH_LOCKOUT_MINUTES` (15), plus a per-client token bucket on all `/v1/auth/*` endpoints (`AUTH_RATE_LIMIT_PER_MINUTE`, 10; in-process like the public limiter). Match recalculation is limited per user (`MATCH_RECALCULATIONS_PER_HOUR`, 6).
- Authorization: every `/v1/me/*` route derives the user from the session; no route accepts a user id. Foreign or missing resources both answer 404. Cross-user tests cover sessions, preferences, saved jobs, recommendations, match details and recalculation.
- Sensitive actions re-confirm the password (`POST /v1/me/password`, `DELETE /v1/me`; wrong password → 403 `wrong_password`, so clients do not mistake it for an expired session).
- Security audit trail (`security_audit_events`): registration, logins (success/failure/blocked with reason code), session revocation, password change/reset, verification, identity linking, status changes, deletion. Details hold ids and reason codes only — never passwords, tokens, digests or email links.
- Logging: the default `NullMailer` logs only the message kind; tests assert that passwords, session tokens, one-time tokens and their digests never reach logs. Alembic's logging setup no longer disables application loggers.
- Operators can disable/enable an account via `POST /v1/admin/users/{id}/status` (still the interim shared admin token; per-user roles remain future work).
- Telegram identities: model and verified-linking contract only; Mini App init-data validation is not implemented yet.

### Telegram bot and notifications (Batch 4)
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` are server-side settings (`SecretStr`), blank means unset. The token appears only in Bot API request URLs: the client never puts URLs or transport exception text into errors, `repr` hides it, `httpx`/`httpcore` request logging is held at WARNING, and a log filter replaces anything shaped like `bot<id>:<secret>` with `bot<redacted>`. No token is stored in the database. The admin and history APIs never return message text, chat ids or tokens.
- Webhook: 404 unless a token and secret are configured; `X-Telegram-Bot-Api-Secret-Token` compared in constant time (401 otherwise); body ≤ `TELEGRAM_WEBHOOK_MAX_BODY_BYTES`; malformed updates 400; each `update_id` handled once. Telegram user ids are trusted only because the request is authenticated this way; no endpoint accepts a client-supplied Telegram id.
- Linking codes: 192 random bits, SHA-256 digest stored, 10-minute expiry, single use (row locked while consumed), newer codes supersede older ones, 5 per user per hour, refused after 3 failed attempts, private chats only. One Telegram account maps to at most one SCREED account and vice versa (database unique constraints). Link, refusal and unlink events are audited without secrets.
- Unlinking requires the signed-in user (API) or the linked Telegram account plus an explicit confirmation (bot). It removes the identity and stops deliveries; queued alerts are cancelled and every delivery re-checks the channel immediately before sending.
- Messages escape all dynamic text (HTML parse mode) and only emit http(s) links.
- Notification history and settings endpoints are scoped to the session's user; another user's notification answers 404. Admin retry is limited to failed notifications and is logged as a transition.
- Not yet verified with a real bot: the behaviour above is tested against a mocked Bot API only.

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
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: strict-origin-when-cross-origin`. CORS is off unless `CORS_ALLOWED_ORIGINS` lists origins; since Batch 3 it then allows `GET, POST, PUT, PATCH, DELETE` with the `Authorization` header, never credentials (cookies), because sessions are bearer tokens.
- Synthetic fixture jobs, companies-only-with-synthetic-jobs and fixture sources are never served when fixtures are not allowed (production).

## Data protection
- Implemented (Batch 3): self-service data export (`GET /v1/me/export`) and account deletion (`DELETE /v1/me`, cascading; audit events anonymised); retention for sessions, tokens (7 days after expiry/use) and audit events (365 days). Still required before launch: a privacy notice and an owner-approved retention policy.
- Keep user application notes private.
- Minimize retained source payloads and candidate personal data.
- Use TLS for external service connections.
- Maintain backups and test restoration.

## Public repository
This repository is intentionally public. Public visibility does not mean secrets or user data may be committed. No open-source license has been selected; do not assume third parties have a license to reuse the project.
