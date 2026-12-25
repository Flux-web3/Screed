# SCREED Security and Privacy Requirements

## Secrets
- Keep Neon URLs, Telegram tokens, source API keys and signing secrets in server-side environment configuration.
- Commit placeholders only in .env.example.
- Never commit .env, private exports, user data, credentials or production logs.
- Rotate credentials after suspected exposure.
- **Production startup guard (Batch 7, D-049).** With `ENVIRONMENT=production`, the API, worker and CLIs refuse to start on unsafe settings, and so does the web server (`src/instrumentation.ts`). The error names variables, never values. Refused settings:
  - no `DATABASE_URL`;
  - non-https `APP_BASE_URL`;
  - `*` or `http://` CORS origins;
  - an admin token or webhook secret shorter than 32 characters;
  - fixture sources allowed;
  - the `memory` rate-limit backend, or a missing `RATE_LIMIT_HASH_SECRET`;
  - disabled rate limits;
  - `memory`/`file` email, or incomplete SMTP;
  - required email verification without SMTP;
  - text logs;
  - a relay secret shorter than 32 characters.
  - On the web: a non-https site URL, a missing API URL, or `SCREED_COOKIE_SECURE=false`.
- **Log redaction (Batch 7).** Both formatters redact:
  - Telegram bot tokens;
  - SCREED session and one-time tokens;
  - passwords in URLs;
  - `token=`, `key=`, `secret=` and `app_key=` query values.

  This covers messages, structured fields and tracebacks. Unhandled errors return `{"detail":"Internal server error","code":"internal_error","request_id":…}`, and the traceback goes only to the log.

## Authentication and authorization
- Validate Telegram Mini App initialization data server-side using Telegram's official verification procedure and freshness checks (implemented in Batch 5; see below).
- Authorize every user-owned resource at the API boundary.
- Test cross-user access denial for preferences, saved searches, bookmarks and application records.
- Keep admin operations authenticated and role-restricted.
- Never expose privileged database credentials to the browser.

Implemented in Batch 2 (interim, until accounts and roles exist): `/v1/admin/*` requires `Authorization: Bearer <ADMIN_API_TOKEN>`, compared in constant time. When `ADMIN_API_TOKEN` is unset the admin routes answer 404, so they are off by default. The token is a single shared operator secret — replace it with per-user roles when authentication lands, and rotate it on any suspected exposure. Admin responses contain operational data only (run counters, error codes, truncated summaries without URL query strings), never credentials.

### Accounts and sessions (Batch 3)
- Passwords: Argon2id via `argon2-cffi`; policy = 12–128 characters, not blank, must not contain the email. Never logged, never returned, never in exports.
- Session tokens (`scr_s_…`) and one-time tokens (`scr_t_…`) are 256-bit random values; only SHA-256 digests are stored. Sessions expire (absolute 720 h, idle 168 h), are revocable individually, per user (`logout-all`) and automatically on password change/reset and account disable; at most 20 live sessions per user.
- Enumeration protection: identical 202 responses for registration and reset requests whether or not the account exists; identical 401 for unknown account, wrong password and lockout, with dummy-hash verification for comparable timing. Disabled and unverified accounts get 403 only *after* the correct password is presented.
- Brute force: account lockout after `AUTH_MAX_FAILED_LOGINS` (10) failures for `AUTH_LOCKOUT_MINUTES` (15), plus a per-client limit on all `/v1/auth/*` endpoints (`AUTH_RATE_LIMIT_PER_MINUTE`, 10), shared across API instances through PostgreSQL since Batch 7. Since Batch 7 there are also these limits:
  - password-reset requests: 5 per hour per email address, whichever IP they come from;
  - Mini App sign-in: `TELEGRAM_RATE_LIMIT_PER_HOUR` (30) per client. Match recalculation is limited per user (`MATCH_RECALCULATIONS_PER_HOUR`, 6).
- Authorization: every `/v1/me/*` route derives the user from the session; no route accepts a user id. Foreign or missing resources both answer 404. Cross-user tests cover sessions, preferences, saved jobs, recommendations, match details and recalculation.
- Sensitive actions re-confirm the password (`POST /v1/me/password`, `DELETE /v1/me`; wrong password → 403 `wrong_password`, so clients do not mistake it for an expired session). An account with no password (created from Telegram) deletes itself with `confirm: "DELETE"` from a session opened in the last 15 minutes, else 403 `reauthentication_required`. Telegram cannot be unlinked from such an account (D-084). Known gap: someone who forgot their password cannot delete the account until email reset works (D-085).
- Security audit trail (`security_audit_events`): registration, logins (success/failure/blocked with reason code), session revocation, password change/reset, verification, identity linking, status changes, deletion. Details hold ids and reason codes only — never passwords, tokens, digests or email links.
- Logging: the default `NullMailer` logs only the message kind; tests assert that passwords, session tokens, one-time tokens and their digests never reach logs. Alembic's logging setup no longer disables application loggers.
- Operators can disable/enable an account via `POST /v1/admin/users/{id}/status` (still the interim shared admin token; per-user roles remain future work).
- Telegram identities: linked through the bot (Batch 4). Mini App sign-in validates init data (Batch 5).

### Telegram bot and notifications (Batch 4)
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` are server-side settings (`SecretStr`), blank means unset. The token appears only in Bot API request URLs: the client never puts URLs or transport exception text into errors, `repr` hides it, `httpx`/`httpcore` request logging is held at WARNING, and a log filter replaces anything shaped like `bot<id>:<secret>` with `bot<redacted>`. No token is stored in the database. The admin and history APIs never return message text, chat ids or tokens.
- Webhook: 404 unless a token and secret are configured; `X-Telegram-Bot-Api-Secret-Token` compared in constant time (401 otherwise); body ≤ `TELEGRAM_WEBHOOK_MAX_BODY_BYTES`; malformed updates 400; each `update_id` handled once. Telegram user ids are trusted only because the request is authenticated this way; no endpoint accepts a client-supplied Telegram id.
- Linking codes: 192 random bits, SHA-256 digest stored, 10-minute expiry, single use (row locked while consumed), newer codes supersede older ones, 5 per user per hour, refused after 3 failed attempts, private chats only. One Telegram account maps to at most one SCREED account and vice versa (database unique constraints). Link, refusal and unlink events are audited without secrets.
- Unlinking requires the signed-in user (API) or the linked Telegram account plus an explicit confirmation (bot). It removes the identity and stops deliveries; queued alerts are cancelled and every delivery re-checks the channel immediately before sending.
- Messages escape all dynamic text (HTML parse mode) and only emit http(s) links.
- Notification history and settings endpoints are scoped to the session's user; another user's notification answers 404. Admin retry is limited to failed notifications and is logged as a transition.
- Not yet verified with a real bot: the behaviour above is tested against a mocked Bot API only.

### Website, BFF sessions and Mini App sign-in (Batch 5)
- **Session handling.** The browser never holds an API token. `/api/auth/*` route handlers call the API and store its session token in the `screed_session` cookie:
  - attributes: `HttpOnly`, `Path=/`, expiry equal to the API session's;
  - on the website it is `SameSite=Lax` and `Secure` in production;
  - after Mini App sign-in it is `SameSite=None; Secure; Partitioned` (CHIPS), because Telegram embeds the app in a third-party frame on Telegram Web.

  Tokens are never put in URLs, `localStorage`, `sessionStorage`, logs or client-visible errors. A 401 from the API clears the cookie. The website and Mini App cookies are separate in the browser although they share a name, so signing out and a 401 clear both (`clearSession` in `lib/session.ts`), and sign-out revokes every session token the browser sent. Sign-out revokes the API session first.
- **CSRF and origin checks.** Every state-changing request to `/api/auth/*` and `/api/proxy/*` must carry `x-screed-csrf: 1`. A cross-site form cannot set that header, and a cross-origin script would need CORS, which is not offered. The request must also have an `Origin` equal to the site's own origin, or `Sec-Fetch-Site: same-origin`. Otherwise it gets 403.
- **Proxy allow-list.** `/api/proxy/*` forwards only:
  - `me/*` (authenticated);
  - public catalogue GETs;
  - password-reset and email-verification calls.

  Paths with `..`, `%` or empty segments are rejected. `/v1/admin`, the Telegram webhook and login/registration (which have their own handlers) are not reachable. Request bodies are capped at 64 KB.
- **Caching.** Private pages and every `/api` response send `Cache-Control: private, no-store`. Authenticated API reads are `no-store` on the server. Only public catalogue reads are cached, and they never carry a session. Private pages are `noindex` and disallowed in `robots.txt`.
- **Headers.** Responses send:
  - `X-Content-Type-Options: nosniff`;
  - `Referrer-Policy: strict-origin-when-cross-origin` (`no-referrer` on token pages);
  - a restrictive `Permissions-Policy`;
  - `Content-Security-Policy: frame-ancestors 'self' https://web.telegram.org https://*.telegram.org`, so only Telegram may embed the app.
- **Rate limiting through the BFF.** With `SCREED_TRUST_PROXY_HEADERS=true`, the web server forwards the visitor's address to the API: the rightmost `X-Forwarded-For` entry added by its own trusted proxy. Otherwise every visitor would share the web server's rate-limit bucket.
  - When the API is reached through another proxy (a public API URL, as on Render's free plan), the API would see the web server's address instead.
  - Batch 7 (D-051) adds an authenticated relay for that case. The web server sends `X-Screed-Client-IP` with `X-Screed-Relay-Secret` (`SCREED_CLIENT_IP_RELAY_SECRET` on the web, `API_CLIENT_IP_RELAY_SECRET` on the API, same value).
  - The API compares the secret in constant time and accepts only a valid IP address. Otherwise it ignores both headers.
  - Browser-supplied headers are never forwarded, because the BFF builds its outgoing headers itself.
- **Origins (Batch 7).** CSRF checks accept:
  - the origin derived from the request; `X-Forwarded-Host`/`-Proto` count only when `SCREED_TRUST_PROXY_HEADERS=true`;
  - the configured `NEXT_PUBLIC_SITE_URL`.

  A spoofed forwarded host cannot widen the allowed origins. The site sends `Strict-Transport-Security` when its URL is https.
- **Mini App sign-in** (`POST /v1/auth/telegram/miniapp`, D-039):
  - The browser sends only the raw `initData` string. The request schema forbids any other field. `initDataUnsafe` and any browser-supplied Telegram id are never trusted; the start parameter only picks a page.
  - The API recomputes the HMAC-SHA-256 signature with the bot token (secret key = HMAC("WebAppData", token)) over the sorted data-check string and compares it in constant time.
  - It rejects:
    - missing, oversized (> 4096 chars), malformed or duplicate fields, and bad encoding;
    - a missing or ill-formed hash, or a tampered payload;
    - a missing or non-numeric `auth_date`, one older than `TELEGRAM_INIT_DATA_MAX_AGE_SECONDS` (default 3600), or one more than 60 s in the future;
    - a missing user, or one that is malformed, non-positive or a bot.
  - Every failure answers the same generic 401 `invalid_init_data`; the specific reason goes only to the audit log.
  - Only an identity already linked through the bot signs in (403 `telegram_not_linked` otherwise). Nothing is created or attached from init data.
  - Disabled accounts are refused. The endpoint is rate-limited like other auth endpoints. Without a bot token it answers 503.
  - Tests use synthetic init data signed with a test-only token. They also assert that neither the token nor init data reaches logs.
- **No Telegram code on the website.** The Telegram script loads only on `/miniapp` and inside an active Mini App session. Telegram theme colours are applied only when well-formed and only if they keep 4.5:1 contrast.

## Untrusted source data
- Treat job descriptions and source payloads as untrusted.
- Sanitize rendered content and validate outbound URLs.
- Restrict crawler targets to approved domains where possible.
- Prevent SSRF and access to internal/private network destinations.
- Cap field sizes and validate types before persistence.

Implemented in Build 2: every candidate is validated by `JobCandidate` (lengths, http(s)-only URLs, ISO codes, salary consistency, timezone-aware dates); pages and responses are size-capped; `HttpJsonClient` supports a per-connector host allowlist enforced on redirects and https-only when set; error messages and run summaries never include URL query strings (where provider keys often live) and are truncated; raw payloads are stored only when the source policy permits (`store_raw_payload`); fixture (synthetic) sources are refused in production by default. Rendering-time sanitization of descriptions is still required when job pages are built.

Batch 6 live connectors: each `HttpJsonClient` is pinned to its provider host (`boards-api.greenhouse.io`, `api.lever.co`/`api.eu.lever.co`, `api.adzuna.com`, `jobicy.com`), including redirects. Board tokens and country/region codes are validated against strict patterns before they reach a URL. Provider HTML is converted to plain text (scripts, styles and templates dropped) and stored as text; listings with non-http(s) URLs are rejected. Adzuna credentials are `SecretStr` settings sent only as query parameters to `api.adzuna.com`; query strings are redacted from error messages, `httpx` request logging stays at WARNING, and the admin API reports only whether credentials are configured. Raw provider payloads are not stored for any live source.

## Public API abuse protection (Batch 2, shared limits in Batch 7)
- Per-client rate limit on `/v1/*` (`API_RATE_LIMIT_PER_MINUTE`, default 120; 429 with `Retry-After`).
- **Since Batch 7 the state is in PostgreSQL** (`rate_limit_counters`, D-047), so the limit holds across instances.
  - One atomic `INSERT … ON CONFLICT DO UPDATE` per limited request implements a sliding-window counter (previous and current window).
  - Keys are HMAC-SHA-256 of scope and identifier under `RATE_LIMIT_HASH_SECRET`, so **no raw IP address or email is stored**.
  - Expired rows are pruned by the worker's prune task.
  - If the database is unavailable the limiter fails open with a warning. The request itself would then fail on its own database work, which avoids a second outage mode.
  - `RATE_LIMIT_BACKEND=memory` keeps the old per-process token bucket for local development; it is refused in production.
- Client IP comes from the socket unless `API_TRUST_PROXY_HEADERS=true`; then the *rightmost* `X-Forwarded-For` entry (the one appended by the single trusted proxy) is used, never the client-supplied leftmost entries. Enable only behind exactly one trusted proxy.
- Every request's database work runs in one read transaction with `statement_timeout` (`API_STATEMENT_TIMEOUT_MS`, default 5000) set via transaction-local `set_config`, safe behind PgBouncer.
- Inputs are bounded: query ≤ 200 chars, ≤ 20 values per list filter, page size ≤ 50, offsets ≤ 1000, cursors ≤ 500 chars and bound to their sort order; unknown enum values are rejected (422). User text reaches SQL only as bound parameters (`websearch_to_tsquery`, escaped `ILIKE`).
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: strict-origin-when-cross-origin`. CORS is off unless `CORS_ALLOWED_ORIGINS` lists origins; since Batch 3 it then allows `GET, POST, PUT, PATCH, DELETE` with the `Authorization` header, never credentials (cookies), because sessions are bearer tokens.
- Synthetic fixture jobs, companies-only-with-synthetic-jobs and fixture sources are never served when fixtures are not allowed (production).

## Data protection
- Implemented (Batch 3):
  - self-service data export (`GET /v1/me/export`);
  - account deletion (`DELETE /v1/me`, cascading; audit events anonymised);
  - retention for sessions, tokens (7 days after expiry or use) and audit events (365 days).
- Batch 7 additions:
  - The export also includes alert settings, notification channels and alert history. Internal lease and provider fields are left out.
  - Draft privacy and terms pages exist (`/privacy`, `/terms`).
  - Still required before launch: owner/legal approval of their wording and of the retention periods (see "Privacy review").
- Keep user application notes private.
- Minimize retained source payloads and candidate personal data.
- Use TLS for external service connections.
- Maintain backups and test restoration.

### The backup role

`screed_backup` reads the whole database, so its password is as sensitive as the data. It cannot change SCREED's data. It is **not strictly read-only**: PostgreSQL gives every login role a few rights that Neon does not let us remove.

**What it cannot do.** Tested on PostgreSQL 16, both as the tool and as a thief of the password who first switches the read-only default off (`test_backup_role_postgres.py`, 54 kinds of change): change records, tables, schemas, sequences (including `nextval()` and `setval()`), ownership, role memberships, other roles, existing large objects or the database's settings.

1. **Grants** (`python -m screed_api.db.roles backup-grants`): `SELECT` on tables and sequences, `USAGE` on the schema, `CONNECT`, at most 5 connections. Everything else is revoked first, including temporary tables in `screed`.
2. **Read-only sessions.** `default_transaction_read_only` is on for the role. It protects against mistakes of the tool, not against a thief, who can switch it off.
3. **A check before every backup.** The tool refuses a role with any privilege beyond these, one that owns anything in *any* database, or one that is not read-only by default. It also refuses a database with large objects or tables outside `public`, which the backup would not check.

**Residual risks.** Somebody with the password can:

| Action | Worst effect | Noticed by |
|---|---|---|
| Create large objects, in `screed`, `postgres` or `template1` | **Fills Neon's 1 GB. SCREED can then not save anything** until they are removed. Existing data is safe | Monitor (`large_objects_found`, `database_size_high`); the next backup refuses |
| Change the role's own password | Backups stop | The next backup fails and the heartbeat alerts |
| Change the role's own settings or default privileges | None on SCREED: it owns nothing others use | The next backup refuses |
| Download the data again and again, or keep the database busy | A data breach. **5 GB of transfer or 100 compute hours suspend the database** until the next month | Neon's project page; then the monitor (`database_unavailable`) |
| Hold locks, or write messages to PostgreSQL's log | Delays a migration or a backup; uses up history storage | A migration or backup that waits or refuses |

The last two are open to anyone with any database password, also a strictly read-only one. None of this is prevented, only noticed, and a fast attacker can fill the storage before any alert. What limits the risk is that one secret, in one private repository with one user, holds the password.

**What we checked to remove them** (23 December 2026):

| Option | Result |
|---|---|
| Revoke the functions that create large objects | Impossible for us. They belong to Neon's `cloud_admin`; production's catalogue shows no right to revoke. Neon: "[Any role can create large objects, and you can't prevent it](https://neon.com/docs/manage/database-access)" |
| Revoke access to `postgres` and `template1` | Impossible for the same reason (same page) |
| Stop a role from changing its password or settings | PostgreSQL has no such right to take away ([ALTER ROLE](https://www.postgresql.org/docs/16/sql-alterrole.html)). Event triggers do not see roles ([definition](https://www.postgresql.org/docs/16/event-trigger-definition.html)) |
| Neon's own read-only roles (`neon roles create --access read_only`) | The same ordinary role with fewer checks |
| **Back up from a Neon read replica** | **Helps, free, optional.** A replica refuses all of the first three rows, whatever the role's settings. The password still works on the main address, which the secret would then not contain. Tested on a PostgreSQL 16 standby, not on Neon. Steps: `ops/backup-repository/README.md` |
| Allow only known addresses (IP Allow) | Neon's Scale plan only, and GitHub's runners have no fixed address |
| Copy to a second Neon project and back that up | The only full separation. Logical replication keeps the database awake, which passes the Free plan's compute hours, and cannot be switched off again |
| A Neon API key instead of a password | Worse: a project key can change and delete everything in the project |

**Rotation and recovery:** `RECOVERY.md`, section 7.

## Workflows and their dependencies

Which code runs beside production's secrets (D-100). Reviewed on 24 December 2026.

| Workflow | Secrets | Token | What it runs |
|---|---|---|---|
| Worker, monitor, Telegram | Only in the steps that need them; environment limited to `main` | `contents: read` | Actions by commit, Python packages by hash, SCREED's own checkout |
| Deploy, website deploy | The same, after the owner's approval | `contents: read`, `checks: read` | The same, and the Vercel CLI |
| CI (every pull request) | **None** | `contents: read` | The pull request's code, so it must never get a secret |
| Backup (private repository) | Database address, in one step | Its own repository only | A reviewed commit of the tool; hashes; PostgreSQL's image by digest |

**Updating.** Actions: look up the commit of the new tag with `git ls-remote` and read what changed. Python: the command is at the top of `apps/api/requirements.workflow.lock`; CI fails if it and `requirements.lock` disagree.

**What remains**
- **The Vercel CLI** has a fixed version, but the packages it depends on do not. They run in the deploy job beside the Vercel token. The approval gate is the only guard.
- **GitHub's runner image** and its tools, and Ubuntu's signed packages (`age`, PostgreSQL's client) in the backup job, are trusted as delivered.
- **A pinned version can still have a fault.** `pip-audit` and `npm audit` in CI report known ones; nobody is told between CI runs.
- **CI** installs development tools without hashes and PostgreSQL by tag. It has no secrets, and its result is what the merge relies on.
- **Rolling back** to a release from before the hash file installs by version only, with a warning in the log.
- **Whoever can push to `main`** can change any of this. That is one account; protect it with two-factor sign-in.

## Privacy review (Batch 7)
Reviewed against the code. Items marked *owner/legal* need approval before launch.
- **Collected:**
  - email, password hash, sessions (`client_label` only: **no IP addresses are stored** for sessions or rate limits);
  - preference profiles, saved jobs, matches;
  - application links opened in the last 72 hours (job and time);
  - Telegram user id and chat id once linked;
  - alert settings and history;
  - a security audit trail (ids and reason codes).
- **Export:** every column of every user-owned table, except those listed with a reason in `account_export.py`: the password hash, token and code digests, resume file fingerprints and internal matching and delivery fields. A test compares that list with the database models.
- **Deletion:** cascades through every user-owned table (checked against the models by a test), and audit events and webhook records are anonymised. Deleted accounts cannot sign in (integration test).
- **Session revocation:** single session, all sessions, and automatically on a password change or reset or an account disable.
- **Retention:**
  - sessions and tokens: 7 days after expiry or use;
  - audit: 365 days (`SECURITY_AUDIT_RETENTION_DAYS`), except the record that a user turned reminders on, kept as long as the account (D-097);
  - notification history: 180 days;
  - worker history: 30 days;
  - rate-limit counters: deleted once expired.
  - The periods are configuration; the commitments are *owner/legal*.
- **Logs:** access logs record method, path (no query string), status, duration and request id. Account email logs record only the kind and the recipient's domain. Tokens and passwords are never logged (tests).
- **Source attribution:** shown on every listing (Batch 6). JobPosting structured data only where the source allows it.
- *Owner/legal:*
  - the controller's identity and contact;
  - lawful bases;
  - the processors list (hosting, database, email, Telegram);
  - international transfers;
  - children's use;
  - the governing law;
  - final retention commitments;
  - cookie notice wording.

## Public repository
This repository is intentionally public. Public visibility does not mean secrets or user data may be committed. No open-source license has been selected; do not assume third parties have a license to reuse the project.
