# SCREED Web

The SCREED website and Telegram Mini App: one Next.js + React + TypeScript application (D-037). The Mini App is the same routes and components in a Telegram-aware mode, not a second frontend.

**Status (Batch 5):** implemented and tested against a mock of the SCREED API (unit, contract and Playwright end-to-end tests). Not deployed. Not verified inside a real Telegram client: that needs an owner-authorized bot with its Mini App URL set in BotFather (see [docs/OPERATIONS.md](../../docs/OPERATIONS.md)).

## What it does

- Public: landing page, job search with every filter, sort and cursor pagination the API offers, job details with the original apply link and company pages, registration, sign-in, sign-out, password reset and email verification.
- Signed in: a dashboard with the next useful step, guided setup, and a career map, an application pipeline (board or list), documents and interview preparation.
- Discovery and settings: recommendations with explanations (filter by profile, category and score), preference profiles (create, edit, activate/deactivate, default, recalculate, delete, limit 5), saved jobs including closed ones (filter by text and status), job alert settings with pause/resume and history, Telegram linking status and journey, profile, data export and account deletion.
- Mini App (`/miniapp`): reads Telegram's signed `initData`, has the server verify it, signs in the linked account and opens the page named by the start parameter. It handles Telegram's theme (keeping WCAG contrast), safe areas, viewport, `ready`/`expand` and the Back, Settings and main buttons. In a normal browser it explains how to open it from Telegram and links to the website.

The design system, themes, navigation and accessibility rules are in [docs/DESIGN_SYSTEM.md](../../docs/DESIGN_SYSTEM.md).

Every value shown comes from the API. Nothing is invented: unknown salaries, locations or dates are omitted. Synthetic fixture jobs, which the API returns only where fixture sources are allowed, always carry a visible "Synthetic test data — not a real job" label and never get JobPosting JSON-LD.

## How it talks to the API

The browser talks only to this Next.js server. That server is the backend-for-frontend (BFF, D-038):

- Server Components fetch from the SCREED API on the server (`src/lib/api/server.ts`). Public catalogue reads may be cached for 60–300 s. Anything with a session is `no-store`.
- Sign-in, registration, sign-out and Mini App sign-in go through `/api/auth/*`. Those routes call the API and keep the API session token in an **HttpOnly** cookie (`screed_session`). The token is never in JavaScript, `localStorage` or a URL.
- Browser-side actions call `/api/proxy/<path>`. Requests are forwarded to `/v1/<path>` only for an allow-list of paths (`src/lib/bff.ts`); admin routes are never reachable. Mutations need the `x-screed-csrf: 1` header and a same-origin `Origin` (or `Sec-Fetch-Site: same-origin`). Bodies are limited to 64 KB.
- API types are generated from `openapi.json`, which is exported from FastAPI (`apps/api/scripts/export_openapi.py`). CI fails if either is stale.

## Configuration

| Variable                        | Default                 | Purpose                                                                                                                                                                                |
| ------------------------------- | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `SCREED_API_URL`                | `http://localhost:8000` | API base URL as reached from the Next.js server (server-side only; use the private-network address in production).                                                                     |
| `NEXT_PUBLIC_SITE_URL`          | `http://localhost:3000` | Public origin for canonical URLs, sitemap and JSON-LD. Must equal the API's `APP_BASE_URL`, because email links point here.                                                            |
| `SCREED_COOKIE_SECURE`          | `true` in production    | Set `false` only for local http. Mini App cookies are always `Secure`.                                                                                                                 |
| `SCREED_TRUST_PROXY_HEADERS`    | `false`                 | `true` only behind exactly one trusted proxy. The visitor address is then forwarded to the API for per-visitor rate limiting.                                                          |
| `SCREED_PASSWORD_MIN_LENGTH`    | `12`                    | Shown in forms; keep equal to the API's `AUTH_PASSWORD_MIN_LENGTH` (the API enforces it).                                                                                              |
| `SCREED_CLIENT_IP_RELAY_SECRET` | unset                   | Server-only secret, equal to the API's `API_CLIENT_IP_RELAY_SECRET`. Lets the API trust the forwarded visitor address when another proxy sits between this server and the API (D-051). |

In production (`NODE_ENV=production`) the server refuses to start when `NEXT_PUBLIC_SITE_URL` is not https, when `SCREED_API_URL` is missing, when `SCREED_COOKIE_SECURE=false`, or when the relay secret is shorter than 32 characters (`src/instrumentation.ts`). Test harnesses set `SCREED_LOCAL_TEST_MODE=true` to run a production build on plain http. Never set it in a deployment.

The only secret in the web app is the optional relay secret. The Telegram bot token stays in the API (`TELEGRAM_BOT_TOKEN`) and never reaches this server or the browser.

## Local development

```bash
cd apps/web
npm ci
SCREED_API_URL=http://localhost:8000 SCREED_COOKIE_SECURE=false npm run dev   # API from apps/api running on :8000
```

With a local API that allows fixture sources, every job is synthetic and labelled as such.

To use the app without an API, run the mock: `node tests/mock-api/server.mjs`, then start with `SCREED_API_URL=http://127.0.0.1:4010`. Its fictional "Example …" companies are test data only.

## Checks

```bash
npm run lint          # ESLint (next/core-web-vitals + TypeScript)
npm run format:check  # Prettier
npm run typecheck     # tsc --noEmit
npm run api:types:check
npm test              # Vitest: unit + API contract tests
npm run build         # production build
npm run e2e           # Playwright, desktop + mobile, against the mock API (build first)
```

The end-to-end tests start `tests/mock-api/server.mjs` and `next start`. Nothing contacts a real API, database or Telegram. Axe checks run WCAG 2.2 A/AA rules on every workspace page, in light and dark, at desktop width and at 320px.

### Real integration tests (Batch 7)

```bash
# needs Python with apps/api installed (pip install -e ../api) and a disposable PostgreSQL database
npm run build
INTEGRATION_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/screed_integration \
  npm run test:integration
```

`playwright.integration.config.ts` starts three processes:

- the **real FastAPI app** (`scripts/integration_seed.py` migrates the database and ingests the synthetic fixture boards through the real pipeline, then `uvicorn` starts);
- the production web build;
- a local stand-in for the Telegram Bot API, so nothing reaches Telegram.

The tests cover registration, sign-in and sign-out, search, filters, pagination and job details, preferences and recommendations, saved jobs, alert settings, Telegram linking through the real webhook, export and deletion, session expiry, cross-user denial, and API validation errors. Without `INTEGRATION_DATABASE_URL` the suite fails rather than skipping. `SCREED_PYTHON` selects the Python interpreter (default `python`).
