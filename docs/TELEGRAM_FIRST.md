# Telegram-first architecture

Status: **implemented and tested locally** on branch `claude/telegram-first-redesign`.
Not merged, not deployed. Production needs migration `0015_telegram_login`, which the
owner-approved deploy workflow applies (D-067).

## 1. Findings: where the old code contradicted Telegram-first

| # | Violation | Where | Effect |
|---|---|---|---|
| V1 | The Mini App refused Telegram users with no website account (`TelegramNotLinked`, 403) | `auth/service.py` `miniapp_login` | Opening SCREED from the bot showed "not linked", which the user reported |
| V2 | The bot needed a website account before it worked (`/start` with no link code told users to register on the website) | `telegram/bot.py` | The bot could not be used without the website |
| V3 | The Mini App's "not linked" screen sent users to website sign-in or registration | `components/MiniAppEntry.tsx` | The website was the gateway to Telegram |
| V4 | The website could only sign in with email and password; Telegram could not sign in | `/login`, `/register` | Website users had to keep a separate credential |
| V5 | The bot had no search, no main menu, and no plain-text handling | `telegram/bot.py` | Job discovery in Telegram meant opening links |
| V6 | Website-first copy across the site ("Create a free account", "alerts on Telegram" as an add-on) | `app/page.tsx`, metadata | Gave the wrong product hierarchy |

What already supported Telegram-first, so it was kept rather than rebuilt:
- `User` holds no credentials.
- `UserIdentity(provider='telegram')` is unique per Telegram user.
- `initData` HMAC validation and freshness checks.
- Webhook secret, update deduplication, the one-time link challenge, and `NotificationChannel`.
- Every `/v1/me/*` service (applications, prep, documents, profile, alerts, export and deletion).

## 2. Corrected architecture

```
Telegram user ──► Bot (webhook) ───┐
             └──► Mini App (initData)┼──► ensure_account(telegram_user_id) ──► one User
Website ──► "Continue with Telegram" ┘        (UserIdentity provider=telegram, verified)
            (bot approves the sign-in)              │
                                                    ▼
                         the same /v1/me/* services, the same permissions and the same data
```

- **One identity.** `telegram/identity.py::ensure_account` finds or creates the user that owns a Telegram id. The bot and the Mini App both call it. It is race-safe (a nested transaction plus the unique constraint) and audited (`account_created`).
- **Website sign-in through Telegram** (`POST /v1/auth/telegram/login`, then `/login/poll`):
  1. The website gets a 5-minute, single-use request and a `t.me/<bot>?start=login_…` link.
  2. The bot shows a confirm word and Approve and Decline buttons.
  3. Only the Telegram user who approves is signed in.
  4. The poll token is kept in an httpOnly cookie scoped to the route.
  5. Only hashes are stored (`telegram_login_requests`).
- **Email accounts are kept.** Public email registration stays open. Those accounts link Telegram with the existing one-time link flow, and the account area is still gated on a linked Telegram identity.
- **Merging.** Suppose someone used the bot first and later links Telegram to an email account. If the Telegram-only account holds no data, it is released and the identity moves (`telegram_account_merged`). If it holds data, linking is refused, and the user is told to sign in with Telegram instead. Nothing is ever deleted silently.
- **Notifications** remain Telegram-only. `_ensure_channel` creates a channel only for a brand-new account and never reactivates a blocked chat.

## 3. Interfaces

**Bot**
- Commands: `/start` (creates the account and shows the menu), `/menu`, `/jobs <keywords>` (also `/search`, and any plain text), plus the existing commands for matches, saved jobs, applications, interviews, prep, documents, alerts and settings.
- An inline main menu covers every area and opens the Mini App with `start=home`.
- Resumes, cover letters and profile contents are never sent in Telegram messages.

**Mini App**
- An app shell: website chrome hidden and Telegram theme tokens applied.
- A bottom tab bar: For you, Search, Saved, Applied, More.
- The `/more` hub lists every area.

**Website**
- Telegram-first home page and sign-in ("Continue with Telegram").
- Grouped account navigation (Discover, Career, Settings).
- The email form is still available as a secondary option.

**Design system** (`app/globals.css`)
- Brand cyan→blue→violet from the hexagon mark, on ink neutrals.
- A display type scale, pill controls, and new job cards (monogram, fact chips, whole card clickable).
- Empty states and a spinner. Reduced motion is respected.
- Every page passes the WCAG 2.2 AA axe checks in the e2e suite.

## 4. Journeys

| # | Journey | Covered by |
|---|---|---|
| 1 | Use the bot without the website | `test_bot_creates_a_telegram_first_account` |
| 2 | Discover, search and save jobs in Telegram | `/jobs`, plain-text search, saved-job callbacks (bot tests) |
| 3 | The Mini App opens the same account | `test_new_telegram_user_gets_an_account_once`, `test_same_telegram_user_maps_to_same_account` |
| 4 | Applications and career tools in the Mini App | the existing e2e suites (applications, prep, documents, profile), all passing |
| 5 | Optionally connect the website | `test_website_sign_in_approved_in_bot` and the declined, expired and bound-to-approver tests |
| 6 | The website shows existing data without a duplicate account | the website session belongs to the same `user_id` as the bot (identity tests) |
| 7 | Changes appear in every interface | a single database and one `/v1/me` service layer; no per-interface copies of data |

Journeys 1 to 3 and 5 still need a **live** check with the authorized test account once this is deployed. Mocked tests are not evidence that the live integration works.

## 5. Remaining launch blockers

1. **Merge, deploy and migrate.** Merge this PR, then run the deploy workflow; it applies migration 0015. Both need owner approval. After deploying, confirm that `screed_app` has DML on `telegram_login_requests`.
2. **Live smoke test** with the authorized test account only: `/start`, `/jobs`, the Mini App opening, and website sign-in approved in the bot.
3. **Rotate the `screed_app` database password.** It was exposed in a working session. Then update Vercel's `DATABASE_URL` and redeploy.
4. **No live job sources.** Discovery shows only fixtures or nothing until a source's rights are verified (D-065).
5. **Readiness items still open:** an off-site backup (the `age` recipient) and confirmed alerting from the monitoring workflow.
