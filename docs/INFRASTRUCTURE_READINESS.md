# Infrastructure readiness (R2)

Status: **assessment only.** No Neon or Render resource exists, nothing is deployed, no
secret has been generated, and no backup has been taken on real infrastructure. Every
statement about the repository below was checked against `main` at `4e16c63`; every
provider fact cites the official page read on **2026-12-20**. Provider limits change:
re-read the cited page before acting on a number.

Related: deploy mechanics `DEPLOYMENT.md`, launch procedure `PRODUCTION_LAUNCH.md`,
recovery `RECOVERY.md`, step-by-step staging `PRIVATE_STAGING_RUNBOOK.md`.

## 1. Provider facts that drive the design

### Neon (Free plan)
Sources: [pricing](https://neon.com/pricing), [plans](https://neon.com/docs/introduction/plans),
[connection pooling](https://neon.com/docs/connect/connection-pooling),
[scale to zero](https://neon.com/docs/introduction/scale-to-zero),
[instant restore](https://neon.com/docs/introduction/branch-restore),
[backups](https://neon.com/docs/guides/backups),
[connect securely](https://neon.com/docs/connect/connect-securely),
[SQLAlchemy](https://neon.com/docs/guides/sqlalchemy).

| Fact | Free plan | Consequence for SCREED |
|---|---|---|
| Price | $0, no card | Fits the zero-cost constraint. |
| Projects / branches | 100 projects; 10 branches per project | Staging and production can be **separate projects** (strongest isolation) at no cost. |
| Storage | 1 GB per project (writes fail at the limit) | Ample for an empty or small catalogue; `OPS_DATABASE_SIZE_WARN_MB=400` warns early. |
| Compute | 100 CU-hours per project per month; autoscale to 2 CU | ≈400 h at 0.25 CU. Exhaustion **suspends the compute until next month** (connections fail with SQLSTATE 53000). |
| Scale to zero | After 5 min idle; **cannot be disabled on Free** | First query after idle pays a resume ("a few hundred milliseconds" per Neon; not measured by us). |
| Egress | 5 GB public transfer per project per month; over it the compute is suspended | Keep dumps and analytics queries modest. |
| Pooling | PgBouncer, `pool_mode=transaction`, host has `-pooler` suffix, up to 10,000 client connections | No session state, `SET`, `LISTEN`, SQL `PREPARE` or session advisory locks over the pooled URL. |
| Migrations / dumps | Must use the **direct** (unpooled) URL | Matches `DATABASE_DIRECT_URL`. |
| TLS | Required; console strings carry `sslmode=require&channel_binding=require` | Keep both parameters in both URLs. |
| Point-in-time restore | 6 h window, max 1 GB history | A mistake found after 6 h can only be repaired from a dump or a snapshot. |
| Snapshots / scheduled backups | 1 manual snapshot; **no scheduled backups** | Off-platform `pg_dump` is the only durable backup on Free. |
| Cheapest paid | Launch: pay-as-you-go, $0.106/CU-h, $0.35/GB-month storage, history up to 7 days ($0.20/GB-month), scheduled backups | Upgrade path if 6 h PITR is unacceptable. |

**Repository compatibility (checked in code):**
- `db/session.py`: runtime engine uses `pool_size=2`, `pool_recycle=300` (matches Neon's 5-minute suspend), `prepare_threshold=None` (no server-side prepared statements through PgBouncer). `pool_pre_ping=False`; Neon's SQLAlchemy guide recommends `pool_pre_ping=True` to survive a connection closed during suspension. With `pool_recycle=300` the risk is limited to a connection that is exactly at the suspend boundary; recorded as gap G-6, not changed.
- Migrations take the direct URL from settings and hold an advisory lock on that **direct** connection (`release.py`, `migrations/env.py`), which is correct; the source-run guard deliberately avoids session advisory locks (`models/source.py`).
- `recovery.py` passes `sslmode` through to `pg_dump`/`pg_restore`.

### Render (Free web services)
Sources: [pricing](https://render.com/pricing), [free](https://render.com/docs/free),
[deploy hooks](https://render.com/docs/deploy-hooks), [health checks](https://render.com/docs/health-checks),
[background workers](https://render.com/docs/background-workers), [cron jobs](https://render.com/docs/cronjobs),
[environment variables](https://render.com/docs/environment-variables),
[custom domains](https://render.com/docs/custom-domains), [Blueprint spec](https://render.com/docs/blueprint-spec),
[private network](https://render.com/docs/private-network).

| Fact | Free | Consequence for SCREED |
|---|---|---|
| Instance hours | 750 per **workspace** per month; exhausting them suspends every free service | Two always-on services need ~1,488 h, so both must be allowed to sleep. A staging copy in the same workspace shares the same 750 h. |
| Spin-down / cold start | After 15 min without inbound traffic; spin-up "about one minute" | First visitor after idle waits; the deploy workflow already waits up to 30 min per service. |
| Size | 0.1 CPU, 512 MB RAM, one instance | Adequate for a private, low-traffic deployment; no load test has been run. |
| Restrictions | No persistent disk, SSH, shell, one-off jobs or scaling; Render may restart a free service at any time | SCREED keeps no disk state (already enforced). Migrations run from GitHub Actions, not on Render. |
| Outbound ports | **25, 465 and 587 blocked** | **SMTP email cannot be sent from a free service.** The API's only real email backend is SMTP, so email needs either a paid instance or a new HTTPS-API email backend (gap G-2). |
| Private network | Free services can send but not receive | Website → API over the public HTTPS URL (already designed, with the client-IP relay). |
| Bandwidth / builds | Hobby: 5 GB outbound/month, 500 pipeline minutes/month | Running out without a card suspends free services (bandwidth) or builds. |
| Background worker | **No free tier**; cheapest $7/month (512 MB) | Not in the Blueprint. Owner decision (section 3). |
| Cron job | **No free tier**; $0.00016/min with a $1/month minimum per cron service | Cheapest paid scheduler. |
| Health check | HTTP 2xx/3xx within 5 s; new deploy must pass within 15 min or is cancelled; 60 s of failures restarts the instance | `/health/live` and `/healthz` never touch the database (verified in code). |
| Deploy hooks | `https://api.render.com/deploy/srv-…?key=…`; `&ref=<sha>` deploys a specific commit | Matches `deploy.yml`. A bad SHA returns 404, a suspended service 409. |
| `RENDER_GIT_COMMIT` | Set at build time and runtime | `deploy.yml` reads it through `/health/live` and `/healthz`. |
| Custom domains | Included on Hobby (2 per workspace, then $0.25/month each); automatic TLS; HTTP→HTTPS redirect | No extra cost for `screed-api` + `screed-web` on custom subdomains. |
| Blueprint | `autoDeploy` is **deprecated**; replaced by `autoDeployTrigger` (`commit`, `checksPass`, `off`). If both are present `autoDeployTrigger` wins; if omitted on a new service the default is `commit` | `render.yaml` now uses `autoDeployTrigger: "off"` (G-1 fix, pending merge). |

## 2. `render.yaml` against the intended architecture

| Item | Finding |
|---|---|
| Services | `screed-api` (Python) and `screed-web` (Node), both `plan: free`. No worker, no Render database. **Matches** the intended free architecture. |
| Build | API `pip install -r requirements.lock && pip install --no-deps . && pip check`; web `npm ci && npm run build`. Reproducible, locked. **Matches.** |
| Start | `uvicorn … --port $PORT --no-server-header`; `npx next start -p $PORT`. **Matches.** |
| Health | `/health/live`, `/healthz`: no database access. **Matches.** |
| Migrations | Not run on Render (pre-deploy commands are paid); applied by `deploy.yml` over the direct URL. **Matches.** |
| Auto-deploy | `autoDeployTrigger: "off"` on both services; the deprecated `autoDeploy` is removed. Validated against Render's published schema (`render.com/schema/render.yaml.json`, enum `off`/`commit`/`checksPass`); `test_deploy_config_unit.py` asserts it. **G-1 fixed** in the G-1 PR (must be merged before the Blueprint is applied). |
| Secrets | `sync: false` for every secret; `generateValue` only for `RATE_LIMIT_HASH_SECRET`. No secret in the file. **Matches.** |
| Safety defaults | `INGESTION_ALLOW_FIXTURE_SOURCES=false`, `WORKER_SCHEDULE_FIXTURE_SOURCES=false`, `EMAIL_BACKEND=none`, `RATE_LIMIT_BACKEND=postgres`, `LOG_FORMAT=json`. **Matches.** |
| Region | Not set, so Render's default (`oregon`) applies and **cannot be changed later**. Neon's region should be chosen to match (gap G-7, owner decision). |
| Staging | The Blueprint describes one environment. A staging copy needs a second Blueprint instance with different service names, or manual services (runbook step 3). |

## 3. Deployment architecture

```
                      Internet (HTTPS only; TLS by Render)
          ┌──────────────────────┬──────────────────────────┐
   Browser / Telegram Mini App   │                 Telegram Bot API (later, gated)
          │                      │                          │ webhook (later)
          ▼                      │                          ▼
  screed-web (Render free) ──HTTPS + relay secret──▶ screed-api (Render free)
  Next.js: pages, BFF session     public URL          FastAPI: /v1, /health, admin API
  cookie, /admin console (off)                        │ pooled URL (TLS)
                                                      ▼
                                   Neon project (prod) ── branch: main (production data)
                                   PgBouncer -pooler host     └─ restore points / snapshot
                                      ▲ direct URL (TLS)
  GitHub Actions ─────────────────────┘ deploy.yml: preflight + migrate (production env, reviewers)
     │                                   monitor.yml: hourly health (production-monitor env)
     └── deploy hooks (&ref=sha) ──▶ Render

  Worker (screed-worker): NOT DEPLOYED. Needs an owner-approved scheduler (options below).
```

**Dependencies and failure points**

| Component | Depends on | Failure effect | Detection |
|---|---|---|---|
| `screed-web` | `screed-api` public URL | Pages render error states; health `/healthz` still green | `release verify`, monitor (API only) |
| `screed-api` | Neon pooled URL | `/health/ready` fails; user requests 5xx; `/health/live` stays green | monitor checks `/v1/admin/health` (database-backed) hourly |
| Neon compute | Free CU-hours, egress | Suspended until next month | Monitor fails; Neon console |
| Render workspace | 750 h, 5 GB bandwidth | All free services suspended | Monitor fails |
| Deploy path | GitHub Actions + `production` environment + deploy hooks | Deploy stops at the failed gate; nothing auto-rolls back | Workflow summary |
| Worker (future) | Scheduler + direct DB reachability | Catalogue goes stale; alerts stop | `worker_stalled` / admin health |

**Worker options (unchanged decision, updated prices).** A: Render background worker, $7/month,
always on. B: Render cron job running `screed-worker once`, ≥$1/month plus per-minute usage.
C: GitHub Actions schedule (free for a public repository; schedules can be delayed or skipped;
production `DATABASE_URL` becomes an Actions secret). No worker is needed for the empty-catalogue
validation. Recommendation for R5: **B** for reliability at near-zero cost, or **C** if strictly
$0 is required and delay is acceptable. Not implemented; owner decision.

## 4. Configuration and security audit

| Area | State in code | Finding |
|---|---|---|
| Production startup guard | `Settings.production_problems()` refuses: fixture sources on, non-postgres rate limits, short/missing `RATE_LIMIT_HASH_SECRET`, short `ADMIN_API_TOKEN`, bot token without webhook secret, memory/file email, non-JSON logs | Strong. |
| Environment variables | API ≈100 settings (`config.py`); web 7 runtime (`SCREED_API_URL`, `SCREED_CLIENT_IP_RELAY_SECRET`, `SCREED_COOKIE_SECURE`, `SCREED_TRUST_PROXY_HEADERS`, `SCREED_PASSWORD_MIN_LENGTH`, `NEXT_PUBLIC_SITE_URL`, `SCREED_ADMIN_UI_ENABLED`) | All production-relevant ones are documented in `DEPLOYMENT.md` and `render.yaml`. The checklist is in the runbook, section 4. |
| CORS | `CORS_ALLOWED_ORIGINS=[]` | Correct: the browser talks only to the website (BFF), never to the API. |
| Sessions | HttpOnly cookie (`session.ts`); admin token cookie HttpOnly, SameSite=Strict, scoped to `/admin`; `SCREED_COOKIE_SECURE=true` | Correct for HTTPS. Requires the site to be served only over HTTPS (Render enforces). |
| Proxy trust | `API_TRUST_PROXY_HEADERS=true`, `SCREED_TRUST_PROXY_HEADERS=true`, relay secret ≥32 chars | Correct behind Render; both relay secrets must match. |
| Admin access | `ADMIN_API_TOKEN` (≥32 chars) for `/v1/admin`; web console off unless `SCREED_ADMIN_UI_ENABLED=true` | Single shared token, no per-operator identity (gap G-5, acceptable for one operator). |
| Database permissions | One Neon role (owner) used for runtime and migrations | **Gap G-4:** runtime uses an owner role that can drop tables. Least privilege (separate runtime role with DML only) is recommended before public launch; not required for private staging. |
| Secrets | Render `sync: false`; GitHub environment secrets; nothing in git (scan clean in R1) | Correct. The deploy workflow passes secrets only through `env`. |
| HTTPS | Render-managed TLS; HTTP→HTTPS redirect | `APP_BASE_URL`, `NEXT_PUBLIC_SITE_URL`, `SCREED_API_URL` must all be `https://`. |
| Staging/production isolation | Not yet designed in config | Separate Neon **projects**, separate Render services, separate secrets (never shared), separate GitHub environments. Runbook section 4. |
| "Private" deployment | Render free services are reachable by anyone with the URL; `/register` is open; `robots.ts` controls indexing | **Gap G-3:** privacy is obscurity only. There is no invite-only or registration-off switch. Acceptable for an empty-catalogue infrastructure test if the owner accepts it; otherwise a small code change is needed (owner decision). |

## 5. Domain, DNS and TLS

- **Minimum (no domain):** use `https://screed-api.onrender.com` and `https://screed-web.onrender.com` (actual names are assigned by Render if taken). TLS is automatic. Zero cost. Recommended for private staging.
- **Custom domain (when the owner chooses one):** e.g. `app.<domain>` → website, `api.<domain>` → API. Add each as a custom domain on its Render service, then create a **CNAME** from the subdomain to the service's `onrender.com` host at the DNS provider. Remove any `AAAA` records for those names. If CAA records exist, allow `letsencrypt.org` and `pki.goog`. Render issues and renews certificates. Apex domains need the provider-specific record from Render's provider guide (not verified here).
- After a domain change, update `APP_BASE_URL`, `NEXT_PUBLIC_SITE_URL`, `SCREED_API_URL`, `PUBLIC_WEB_URL` (when Telegram is enabled) and the GitHub variables `SCREED_API_URL`, `SCREED_WEB_URL`, then redeploy and `release verify`.
- Telegram Mini Apps require an HTTPS URL; `onrender.com` satisfies this.

## 6. Backup and operational readiness

Existing tooling (CI-verified on disposable PostgreSQL 16, **never run against Neon**):
`python -m screed_api.recovery backup|restore|verify` and the procedures in `RECOVERY.md`.

**Recommended policy (proposal; owner approval required):**

| Item | Private staging | Production (pre-public) |
|---|---|---|
| Restore point before each migration | Neon branch named `pre-deploy-<sha>` (free, 10-branch limit; delete old ones) | Same, mandatory (`deploy.yml` input) |
| Off-platform dump | Before and after the first migration, then weekly | Daily while user data exists |
| Format / storage | `pg_dump -Fc` over the direct URL, **encrypted** (e.g. `age`) before leaving the operator machine | Same. **Never** a plain GitHub Actions artifact: this repository is public. |
| Retention | 4 weekly dumps | 7 daily + 4 weekly; erasure log kept separately (`RECOVERY.md` §8) |
| Restore drill | Once during R4: restore a dump into a scratch Neon branch and run `recovery verify` | Monthly |
| RPO | ≤ 6 h within Neon's history window; otherwise last dump (≤ 7 days staging) | ≤ 6 h (PITR) / ≤ 24 h (dump). Needs Launch plan for a 7-day PITR window. |
| RTO | ≤ 2 h (instant restore or dump restore + redeploy) | ≤ 2 h; measured in the R4 drill |
| Monitoring | `monitor.yml` hourly (GitHub emails on failure) + Render/Neon console | Same, plus an owner-chosen alert recipient |

No backup exists until one is created and verified in R3/R4. Rollback and failure
procedures are already in `PRODUCTION_LAUNCH.md` (deploy failure) and `RECOVERY.md` §1–3.

## 7. Readiness matrix

| # | Requirement | Current state | Evidence | Blocker | Required action | Owner approval |
|---|---|---|---|---|---|---|
| 1 | Code integrated and CI green | Done | `main` `4e16c63`; run 50623329776 (5/5) | — | — | — |
| 2 | `main` protected | Done | Read back via API in R1 (5 checks, admins, no force/delete) | — | — | — |
| 3 | Neon projects (staging, production) | Not created | — | Owner account | Runbook §2 | **Yes** |
| 4 | Render services | Not created | — | Owner account; G-1 PR merge | Merge G-1 PR, then runbook §3 | **Yes** |
| 5 | Blueprint auto-deploy expressed with current field | Fixed in G-1 PR (unmerged) | `render.yaml` validates against Render's schema; test asserts `"off"` | PR merge | Merge the G-1 PR | Yes (PR merge) |
| 6 | Secrets generated and stored | Not done | — | Owner | Runbook §4 | **Yes** |
| 7 | GitHub `production` and `production-monitor` environments | Not created | Not created per handover; this session's API access to environments is refused (HTTP 403), so not independently verified | Owner (Settings) | Runbook §4 | **Yes** |
| 8 | Migrations on real Neon | Never run | CI only | 3, 6, 7 | Runbook §6 via `deploy.yml` | **Yes** |
| 9 | API and website deployed | No | — | 3–8 | Runbook §7–8 | **Yes** |
| 10 | HTTPS / cookies / proxy verified live | No | Static review only | 9 | Runbook §10 | — |
| 11 | Backup taken and restore verified on Neon | No | CI drill only | 8 | Runbook §11 | **Yes** (storage location) |
| 12 | Monitoring live | No | Workflow inert | 7, 9 | Set `SCREED_MONITOR_ENABLED=true` | **Yes** |
| 13 | Email delivery possible | **Blocked on free Render** (SMTP ports blocked) | Render free docs | G-2 | HTTPS email backend (code) or paid instance | **Yes** |
| 14 | Worker execution | Not available free on Render | Render pricing | Owner decision | Choose option A/B/C (R5) | **Yes** |
| 15 | Private access control | Obscurity only | Open `/register` | G-3 | Accept, or add registration switch | **Yes** |
| 16 | Least-privilege DB role | Not done | Single owner role | G-4 | Separate runtime role before public launch | Yes |
| 17 | Domain | None | — | Owner choice | Optional; §5 | **Yes** |
| 18 | Live job sources | None approved | `APPROVED_SOURCES = frozenset()` | Owner + legal | R5 | **Yes** |

## 8. Gaps found in R2

- **G-1** *(fixed in the G-1 PR, pending merge)* `render.yaml` used the deprecated `autoDeploy`; now `autoDeployTrigger: "off"`. Must be merged before the Blueprint is applied (R3).
- **G-2** Free Render blocks outbound SMTP; SCREED's only real email backend is SMTP. Email (password reset, verification) is unavailable on free hosting until an HTTPS email backend exists or the API runs on a paid instance. Blocks R5 email; does not block staging (`EMAIL_BACKEND=none`, verification not required).
- **G-3** No access restriction for a "private" deployment beyond an unpublished URL.
- **G-4** Runtime and migrations share one database owner role.
- **G-5** Admin access is one shared token without per-operator audit identity.
- **G-6** `pool_pre_ping=False` on the runtime engine (Neon recommends `True`); low risk given `pool_recycle=300`. Verify behaviour after Neon suspension in R4 before changing.
- **G-7** Render region defaults to Oregon and is permanent; choose Neon in the nearest AWS region (e.g. `us-west-2`) or pick both deliberately (e.g. Frankfurt + `eu-central-1` for Nigeria/Africa latency).
