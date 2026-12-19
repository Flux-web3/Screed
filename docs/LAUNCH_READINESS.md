# Launch readiness checklist (Batch 7)

Every item has exactly one category:

1. **Implemented and verified.** Code exists and an automated test proves it in CI, against a real PostgreSQL database where relevant. This is *not* production verification: nothing is deployed.
2. **Prepared, awaiting credentials or configuration.** Code, configuration or procedure is ready; it needs a secret, an account or a deployment to be completed or verified.
3. **Awaiting owner decision.**
4. **Blocked externally.** It depends on a third party (provider permission, licence, Telegram).

"Mocked" means a test double stood in for the external service. A mocked result is never production verification.
**No item below is production verified**, because nothing has been deployed.

## Infrastructure and domain
| Item | Category | Evidence and next step |
|---|---|---|
| Domain name and DNS | 3 | Not chosen. Needed for `APP_BASE_URL`, `NEXT_PUBLIC_SITE_URL`, HTTPS, the Mini App URL and the webhook. |
| Render services (API, web) | 2 | `render.yaml` uses free web services and is validated in CI (`test_deploy_config_unit.py`). It needs the owner's Render account and deploy authorization. |
| Background worker hosting | 3 | Options A–D in `docs/DEPLOYMENT.md`. Render workers are paid; the free option has trade-offs. |
| Web ⇄ API client-address chain on Render | 2 | The relay is implemented and tested: a unit test, plus a PostgreSQL test where two visitors behind one web server get separate budgets. Render's real `X-Forwarded-For` chain must be checked on a staging deploy (smoke test 7). |

## Neon (PostgreSQL)
| Item | Category | Evidence and next step |
|---|---|---|
| Schema and migrations 0001–0008 | 1 | CI: `alembic upgrade`/`check`, full downgrade round trip, data-preservation probes 0004–0008. |
| Neon project, branch, pooled and direct URLs | 2 | Needs the owner's Neon account. URLs go only into Render's environment settings. |
| Migration procedure | 2 | Documented: `docs/DEPLOYMENT.md`. Never run against Neon. |
| Backups and restore | 2 | Plan: a Neon branch or snapshot before each migration, plus Neon's history. **A restore drill has not been done**; the free plan's history window is short. |

## Deploys
| Item | Category | Evidence and next step |
|---|---|---|
| Production deploy authorization | 3 | Not given. Nothing is deployed. |
| Deploy-config validation | 1 | CI checks: no committed secrets, free plans only, variables known to the code, production values pass the guard. |
| Production smoke tests | 2 | Written in `docs/DEPLOYMENT.md`; **never run**. The CI HTTP smoke tests run against CI's PostgreSQL, not production. |
| Rollback | 2 | Documented (code, configuration, data, sources); not exercised on a deployment. |

## HTTPS and security
| Item | Category | Evidence and next step |
|---|---|---|
| Production startup guard (API, worker, CLIs, web) | 1 | Unit tests: unsafe settings are refused, and only variable names (never values) are shown. |
| Session cookies `Secure`/`HttpOnly`/`SameSite` | 1 | Unit and e2e tests. Real `Secure` behaviour requires HTTPS on a deployment (2). |
| HSTS header | 2 | Added in `next.config.ts` when the site URL is https. Not observable without a real HTTPS deployment. |
| CSRF (origin + custom header) and allowed origins | 1 | Unit tests; e2e (mock) and integration (real API) tests refuse cross-origin and header-less mutations. |
| Admin not reachable through the website | 1 | Unit tests and e2e (`/api/proxy/admin/*` returns 404). |
| Errors do not expose internals | 1 | Unhandled errors return `{"code":"internal_error","request_id":…}` (unit test). Integration test: API validation errors are shown without internals. |
| Secrets redacted from logs | 1 | Redaction tests cover bot tokens, SCREED tokens, URL passwords and `token=`/`key=` query values, in both the JSON and text formatters. The CI smoke tests grep the logs for tokens. |
| Shared rate limiting (PostgreSQL) | 1 | Tests: concurrency (24 threads, exactly 10 allowed), expiry, multiple app instances, no raw IPs stored, pruning, fails open on database outage. |

## Accounts and email
| Item | Category | Evidence and next step |
|---|---|---|
| Registration, sign in and out, session expiry, revocation, account deletion, export | 1 | API PostgreSQL tests, plus the **real** web⇄API⇄PostgreSQL integration suite (8 tests). |
| Email delivery interface (none / memory / file / smtp) | 1 | Unit tests, including STARTTLS and implicit TLS against a fake SMTP server. **No real email has ever been sent.** |
| Email unavailable is reported honestly | 1 | API, website and integration tests: "no email was sent", and `/v1/capabilities` returns `unavailable`. |
| Email provider and sender domain | 3 | Not chosen. A free-plan SMTP restriction may apply on Render (`docs/DEPLOYMENT.md`). |
| Require verified email | 3 | Stays off until a provider exists; the guard refuses it without SMTP. |

## Telegram
| Item | Category | Evidence and next step |
|---|---|---|
| Bot logic, linking, alerts, webhook secret, duplicate updates | 1 (mocked) | PostgreSQL tests with a mocked Bot API. The integration suite links an account through the real webhook endpoint with a local stand-in for the Bot API. **Not verified with Telegram.** |
| Bot token, username and ownership | 3 | Real bot activation is an owner decision. |
| Webhook registration (`screed-telegram set-webhook`) | 2 | Needs the token, a public https API URL and authorization. Never run. |
| Mini App URL in BotFather; verification in a real Telegram client | 4 | Needs a deployed https site, the owner's bot and a real Telegram client. Init-data validation is tested only with synthetic signed data. |

## Monitoring and operations
| Item | Category | Evidence and next step |
|---|---|---|
| Liveness, readiness, operational health | 1 | Tests: readiness 200/503 and a pending-migration state; admin health is ok/degraded/failing depending on worker heartbeat. CI smoke tests check `/health/ready` and `/v1/admin/health`. |
| Request IDs and structured JSON logs | 1 | Unit tests; the integration run shows request IDs flowing from the web to the API. |
| External uptime monitor and alerting channel | 3 | Not chosen. Poll `/health/ready` no more often than Neon's suspend interval allows (cost). |
| Worker crash recovery | 1 | Lease reclaim test (Batch 2). Each run of `screed-worker once` starts clean. |

## Sources and data
| Item | Category | Evidence and next step |
|---|---|---|
| Live connectors disabled; `APPROVED_SOURCES` empty | 1 | Batch 6 tests; unchanged in Batch 7. |
| Which sources to activate; Nigeria-first vs remote-first | 3 | Owner decisions (`docs/SOURCES.md`). |
| Adzuna commercial licence | 4 | Needs an agreement with Adzuna. |
| Jobicy structured-data permission | 4 | Needs Jobicy's written permission. |
| Nigerian partnerships | 3 | Owner decision. |
| Alerts never sent for synthetic listings | 1 | Integration test: the real worker computes matches on fixture data and creates no alert. |

## Privacy and legal
| Item | Category | Evidence and next step |
|---|---|---|
| Privacy notice and terms pages | 2 | Factual drafts at `/privacy` and `/terms`, marked "Draft" and `noindex`, with "Pending owner/legal decision" markers. |
| Final legal wording, controller identity, governing law, retention commitments | 3 | Owner and legal review (`docs/SECURITY.md` "Privacy review"). |
| Data export completeness | 1 | It now includes alert settings, channels and alert history (PostgreSQL test). |
| Retention jobs (sessions, audit, notifications, rate-limit counters) | 1 | The prune task is tested. The periods themselves are configuration, and their final values need owner approval (3). |
