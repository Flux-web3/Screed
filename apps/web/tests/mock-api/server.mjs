// In-memory mock of the SCREED API for Playwright e2e tests (no network, no
// database, no Telegram). Control endpoints under /__mock let tests reset
// state and simulate empty or failing catalogues.
import { createServer } from "node:http";

import { handleApplications } from "./applications.mjs";
import { handleCandidate } from "./candidate.mjs";
import { handleDocuments } from "./documents.mjs";
import { handlePrep } from "./prep.mjs";
import * as F from "./fixtures.mjs";

const PORT = Number(process.env.MOCK_API_PORT || 4010);

let state;
function reset() {
  state = {
    mode: "normal", // normal | empty | error
    users: new Map(), // email -> {preferences: [], saved: Map, alerts, telegramLinked, profile}
    tokens: new Map(), // token -> email
    lastInitData: null,
    lastForwardedFor: null,
    coverageMeasurable: false,
    duplicates: [structuredClone(F.DUPLICATE)],
    reports: F.jobReports(),
    telegramConfigured: true,
    linkTtlMs: 10 * 60_000,
    signInTooOld: false, // accounts without a password: refuse deletion until re-sign-in
    seq: 0,
    contacts: [], // support contacts, in the owner's order
    clicks: [], // presses on links to original adverts: {job, source, email}
    ownerPresses: true, // false: the owner's dashboard before the first press
  };
}
reset();

function user(email) {
  if (!state.users.has(email)) {
    state.users.set(email, {
      preferences: [],
      saved: new Map(),
      hidden: new Map(),
      viewed: new Map(),
      not_interested: new Map(),
      searches: [],
      alerts: F.alertSettings(),
      telegramLinked: false,
      profile: F.profile(),
    });
  }
  return state.users.get(email);
}

function send(res, status, body) {
  if (body && body.__raw !== undefined) {
    res.writeHead(status, {
      "Content-Type": body.__type,
      "Content-Disposition": body.__disposition,
    });
    return res.end(body.__raw);
  }
  res.writeHead(status, body === undefined ? {} : { "Content-Type": "application/json" });
  res.end(body === undefined ? undefined : JSON.stringify(body));
}
const error = (res, status, detail, code) =>
  send(res, status, code ? { detail, code } : { detail });

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const raw = Buffer.concat(chunks);
  const type = String(req.headers["content-type"] ?? "");
  if (raw.length && !type.includes("json")) return { raw };
  const text = raw.toString("utf8");
  return text ? JSON.parse(text) : undefined;
}

/**
 * Jobs the signed-in caller did not hide, each saying whether they opened it or are not
 * interested in it.
 * Copies of a job count as in the API (same title and company).
 */
function shownTo(req, jobs) {
  const token = (req.headers.authorization || "").replace(/^Bearer /, "");
  const u = state.users.get(state.tokens.get(token));
  if (!u) return jobs;
  return jobs.filter((j) => !marked(u, "hidden", j)).map((j) => labelled(u, j));
}
const marked = (u, mark, job) =>
  [...u[mark].values()].some(
    (m) => m.job.title === job.title && m.job.company?.id === job.company?.id,
  );
const labelled = (u, job) => ({
  ...job,
  viewed: u.viewed.has(job.id),
  not_interested: marked(u, "not_interested", job),
});
const newestFirst = (a, b) =>
  String(b.job.published_at ?? "").localeCompare(String(a.job.published_at ?? ""));
/** An entry on one of the three pages, with the other two marks. */
const listedMark = (u, job, at) => ({
  job_id: job.id,
  title: job.title,
  company_name: job.company?.name ?? null,
  location_text: job.location_text,
  [at]: F.NOW,
  available: true,
  viewed: u.viewed.has(job.id),
  hidden: marked(u, "hidden", job),
  not_interested: marked(u, "not_interested", job),
});

function page(items, url, limit) {
  const offset = Number((url.searchParams.get("cursor") || "o:0").slice(2)) || 0;
  const slice = items.slice(offset, offset + limit);
  const next = offset + limit < items.length ? `o:${offset + limit}` : null;
  return { slice, next };
}

function issue(email) {
  const token = `tok-${++state.seq}`;
  state.tokens.set(token, email);
  return {
    access_token: token,
    token_type: "bearer",
    session_id: "00000000-0000-4000-c000-000000000001",
    expires_at: "2027-01-19T09:00:00Z",
  };
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  const path = url.pathname;
  const method = req.method;
  let body;
  try {
    body = await readBody(req);
  } catch {
    return error(res, 400, "bad json");
  }

  // --- control ---------------------------------------------------------------
  if (path === "/__mock/reset") return (reset(), send(res, 204));
  if (path === "/__mock/mode") return ((state.mode = body.mode), send(res, 204));
  if (path === "/__mock/last-init-data") return send(res, 200, { init_data: state.lastInitData });
  if (path === "/__mock/last-forwarded-for")
    return send(res, 200, { value: state.lastForwardedFor });
  if (path === "/__mock/telegram-configured")
    return ((state.telegramConfigured = body.configured), send(res, 204));
  if (path === "/__mock/link-ttl") return ((state.linkTtlMs = body.ms), send(res, 204));
  if (path === "/__mock/sign-in-too-old")
    return ((state.signInTooOld = body.value), send(res, 204));
  if (path === "/__mock/revoke-sessions") return (state.tokens.clear(), send(res, 204));
  if (path === "/__mock/tg-login") return send(res, 200, Object.assign(state.tgLogin, body));
  if (path === "/__mock/tokens") return send(res, 200, [...state.tokens.keys()]);
  if (path === "/__mock/link-telegram")
    return ((user(body.email).telegramLinked = body.linked ?? true), send(res, 204));

  // Every setup step done, as if the user had filled in the profile.
  if (path === "/__mock/finish-profile") return ((user(body.email).ready = true), send(res, 204));
  if (path === "/__mock/reviewed") return send(res, 200, { times: user(body.email).reviewed ?? 0 });

  if (path === "/__mock/coverage-measurable")
    return ((state.coverageMeasurable = Boolean(body.value)), send(res, 204));

  // --- admin (bearer ADMIN_API_TOKEN, as the real API) ------------------------
  if (path.startsWith("/v1/admin/")) {
    if (req.headers.authorization !== `Bearer ${F.ADMIN_TOKEN}`) {
      return error(res, 401, "Admin authentication required");
    }
    if (method === "GET" && path === "/v1/admin/sources/catalogue") {
      const items = F.SOURCE_CATALOGUE.filter((row) =>
        ["category", "permission", "stage"].every((name) => {
          const wanted = url.searchParams.get(name);
          return !wanted || String(row[name]) === wanted;
        }),
      );
      return send(res, 200, { total: items.length, by_stage: {}, items });
    }
    if (method === "GET" && path === "/v1/admin/sources/readiness") {
      let rows = F.READINESS;
      const st = url.searchParams.get("state");
      if (st) rows = rows.filter((r) => r.readiness_state === st);
      const kind = url.searchParams.get("kind");
      if (kind) rows = rows.filter((r) => r.source_kind === kind);
      const limit = Number(url.searchParams.get("limit") || 50);
      const offset = Number(url.searchParams.get("offset") || 0);
      const byState = {};
      for (const r of rows) byState[r.readiness_state] = (byState[r.readiness_state] || 0) + 1;
      return send(res, 200, {
        total: rows.length,
        limit,
        offset,
        by_state: byState,
        items: rows.slice(offset, offset + limit),
      });
    }
    if (method === "GET" && path === "/v1/admin/coverage") {
      return send(res, 200, state.coverageMeasurable ? F.COVERAGE : F.COVERAGE_NOT_MEASURABLE);
    }
    if (method === "GET" && path === "/v1/admin/coverage/quality") return send(res, 200, F.QUALITY);
    if (method === "GET" && path === "/v1/admin/duplicates") {
      const st = url.searchParams.get("status") || "pending";
      return send(res, 200, {
        status: st,
        pending_total: state.duplicates.filter((d) => d.status === "pending").length,
        items: state.duplicates.filter((d) => d.status === st),
      });
    }
    const decision = path.match(/^\/v1\/admin\/duplicates\/([^/]+)\/decision$/);
    if (method === "POST" && decision) {
      const item = state.duplicates.find((d) => d.id === decision[1]);
      if (!item) return error(res, 404, "Candidate not found");
      if (item.status !== "pending") return error(res, 409, `candidate already ${item.status}`);
      if (!body?.operator) return error(res, 422, "operator required");
      item.status = body.decision === "merge" ? "merged" : "distinct";
      item.canonical_job_id = body.canonical_job_id ?? null;
      item.decided_by = `admin:${body.operator}`;
      item.decided_at = "2026-12-19T09:30:00Z";
      item.decision_note = body.note ?? null;
      return send(res, 200, { id: item.id, status: item.status });
    }
    if (method === "GET" && path === "/v1/admin/abuse") return send(res, 200, F.ABUSE);
    if (method === "GET" && path === "/v1/admin/reports") return send(res, 200, state.reports);
    const reported = path.match(/^\/v1\/admin\/(?:reports|jobs)\/([^/]+)\/(resolve|withdraw)$/);
    if (method === "POST" && reported) {
      if (!state.reports.some((r) => r.job_id === reported[1]))
        return error(res, 404, "No open reports for this job");
      if (reported[2] === "resolve")
        state.reports = state.reports.filter((r) => r.job_id !== reported[1]);
      return send(res, 200, { job_id: reported[1] });
    }
    if (method === "GET" && path === "/v1/admin/runs") {
      let runs = F.RUNS;
      const st = url.searchParams.get("status");
      if (st) runs = runs.filter((r) => r.status === st);
      const limit = Number(url.searchParams.get("limit") || 50);
      const offset = Number(url.searchParams.get("offset") || 0);
      return send(res, 200, runs.slice(offset, offset + limit));
    }
    return error(res, 404, "Not Found");
  }

  // --- public catalogue ------------------------------------------------------
  if (path.startsWith("/v1/jobs") || path.startsWith("/v1/companies")) {
    if (state.mode === "error") return error(res, 500, "Internal Server Error");
  }
  if (method === "GET" && path === "/v1/jobs") {
    if (state.mode === "empty")
      return send(res, 200, { items: [], next_cursor: null, limit: 20, sort: "recent" });
    let jobs = shownTo(req, F.JOBS).filter((j) => j.status !== "closed");
    const any = (names, text) => {
      const terms = names.flatMap((n) => url.searchParams.getAll(n)).map((v) => v.toLowerCase());
      if (terms.length) jobs = jobs.filter((j) => terms.some((t) => text(j).includes(t)));
      return terms.length <= 5;
    };
    const advert = url.searchParams.get("search_in") === "advert";
    const words = (j) => (advert ? F.detail(j).description : j.title).toLowerCase();
    if (!any(["q"], words)) return error(res, 422, "too many");
    const place = (j) => (j.location_text ?? "").toLowerCase();
    if (!any(["location", "place"], place)) return error(res, 422, "too many");
    const days = Number(url.searchParams.get("posted_within_days") || 0);
    jobs = jobs.filter((j) => F.postedWithin(j, days));
    const modes = url.searchParams.getAll("work_mode");
    if (modes.length) jobs = jobs.filter((j) => modes.includes(j.work_mode));
    if (url.searchParams.getAll("support").includes("visa_sponsorship"))
      jobs = jobs.filter((j) => j.visa_sponsorship === "offered");
    const company = url.searchParams.get("company_id");
    if (company) jobs = jobs.filter((j) => j.company?.id === company);
    const limit = Number(url.searchParams.get("limit") || 20);
    const { slice, next } = page(jobs, url, limit);
    return send(res, 200, {
      items: slice,
      next_cursor: next,
      limit,
      sort: url.searchParams.get("sort") || "recent",
    });
  }
  let m;
  if (method === "GET" && (m = path.match(/^\/v1\/jobs\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    return found ? send(res, 200, F.detail(found)) : error(res, 404, "Job not found");
  }
  if (method === "GET" && (m = path.match(/^\/v1\/companies\/([0-9a-f-]{36})$/))) {
    const found = F.COMPANIES.find((c) => c.id === m[1]);
    return found ? send(res, 200, found) : error(res, 404, "Company not found");
  }

  if (method === "GET" && path === "/v1/capabilities") {
    return send(res, 200, {
      email_delivery: state.emailDelivery ?? "available",
      telegram_bot: true,
      telegram_bot_username: "screed_test_bot",
    });
  }
  if (path === "/__mock/clicks") return send(res, 200, state.clicks);
  if (path === "/__mock/fail-clicks") return ((state.failClicks = body.fail), send(res, 204));
  if (path === "/__mock/owner-presses") return ((state.ownerPresses = body.any), send(res, 204));
  if (path === "/__mock/new-matches")
    return ((user(body.email).newMatches = body.count), send(res, 204));
  if (path === "/__mock/fail-new-matches")
    return ((state.failNewMatches = body.fail), send(res, 204));
  if (path === "/__mock/fail-places") return ((state.failPlaces = body.fail), send(res, 204));
  if (path === "/__mock/visits") return send(res, 200, { count: user(body.email).visits ?? 0 });
  if (path === "/__mock/fail-hide") return ((state.failHide = body.fail), send(res, 204));
  if (path === "/__mock/email-delivery")
    return ((state.emailDelivery = body.email_delivery), send(res, 204));

  // --- auth --------------------------------------------------------------------
  if (method === "POST" && path === "/v1/auth/register") {
    return send(res, 202, {
      message:
        "If this email can be used, the account is ready: sign in, and check your inbox to verify your address.",
      status: "accepted",
      email_delivery: "available",
    });
  }
  if (method === "POST" && path === "/v1/auth/login") {
    state.lastForwardedFor = req.headers["x-forwarded-for"] ?? null;
    if (body?.password !== F.PASSWORD)
      return error(res, 401, "Invalid email or password", "invalid_credentials");
    user(body.email);
    return send(res, 200, issue(body.email));
  }
  if (method === "POST" && path === "/v1/auth/telegram/login") {
    state.tgLogin = { status: "pending", fail: [], polls: 0 };
    return send(res, 201, {
      deep_link: "https://t.me/screed_test_bot?start=login_abc",
      poll_token: "poll-token",
      confirm_word: "MANGO",
      expires_at: new Date(Date.now() + 300_000).toISOString(),
    });
  }
  if (method === "POST" && path === "/v1/auth/telegram/login/poll") {
    const login = state.tgLogin;
    if (!login || body?.poll_token !== "poll-token" || login.status === "expired")
      return error(res, 410, "This sign-in request expired. Start again.", "gone");
    login.polls += 1;
    const failure = login.fail.shift();
    if (failure) return error(res, failure, "Try again later", "temporary");
    if (login.status === "refused")
      return error(res, 403, "Sign-in was declined in Telegram.", "forbidden");
    if (login.status === "pending") return send(res, 202, { status: "pending" });
    state.tgLogin = null; // An approval is collected once.
    user(F.TELEGRAM_ACCOUNT).telegramLinked = true;
    return send(res, 200, issue(F.TELEGRAM_ACCOUNT));
  }
  if (method === "POST" && path === "/v1/auth/telegram/miniapp") {
    state.lastInitData = body?.init_data ?? null;
    const raw = String(body?.init_data ?? "");
    if (raw.includes("signed=linked")) {
      const email = F.TELEGRAM_ACCOUNT;
      user(email).telegramLinked = true;
      return send(res, 200, issue(email));
    }
    if (raw.includes("signed=unlinked")) {
      return error(
        res,
        403,
        "This Telegram account is not linked to a SCREED account.",
        "telegram_not_linked",
      );
    }
    return error(
      res,
      401,
      "Telegram sign-in data is invalid or expired. Reopen the Mini App.",
      "invalid_init_data",
    );
  }
  if (method === "POST" && path === "/v1/auth/password-reset/request") {
    return send(res, 202, {
      message: "If an account exists for this email, a reset link has been sent.",
      status: "accepted",
      email_delivery: "available",
    });
  }
  if (method === "POST" && path === "/v1/auth/password-reset/confirm") {
    return body?.token === "good-token"
      ? send(res, 204)
      : error(res, 400, "This link is invalid or has expired", "invalid_token");
  }
  if (method === "POST" && path === "/v1/auth/email-verification/confirm") {
    return body?.token === "good-token"
      ? send(res, 204)
      : error(res, 400, "This link is invalid or has expired", "invalid_token");
  }

  // --- signed-in ----------------------------------------------------------------
  const token = (req.headers.authorization || "").replace(/^Bearer /, "");
  const email = state.tokens.get(token);
  if (
    path.startsWith("/v1/me") ||
    path.startsWith("/v1/owner") ||
    path === "/v1/auth/logout" ||
    path === "/v1/auth/logout-all" ||
    path === "/v1/auth/email-verification/request"
  ) {
    if (!email) return error(res, 401, "Not authenticated", "not_authenticated");
  }
  const u = email ? user(email) : null;

  if (method === "POST" && (m = path.match(/^\/v1\/jobs\/([0-9a-f-]{36})\/clicks$/))) {
    if (state.failClicks) return error(res, 503, "SCREED is busy. Please try again.");
    state.clicks.push({ job: m[1], source: body.source_key, email: email ?? null });
    return send(res, 204);
  }
  if (path.startsWith("/v1/owner") && email !== F.OWNER_ACCOUNT)
    return error(res, 404, "Not Found");
  if (path === "/v1/support")
    return send(
      res,
      200,
      state.contacts
        .filter((c) => c.active)
        .map(({ id, kind, label, value, href, note }) => ({ id, kind, label, value, href, note })),
    );
  if (path === "/v1/owner/contacts" && method === "GET") return send(res, 200, state.contacts);
  if (path === "/v1/owner/contacts" && method === "POST") {
    if (body.value === "refuse me") return error(res, 422, "Enter an e-mail address");
    const id = `00000000-0000-4000-c000-${String(++state.seq).padStart(12, "0")}`;
    state.contacts.push(F.supportContact(id, body));
    return send(res, 201, state.contacts.at(-1));
  }
  if (path === "/v1/owner/contacts/order") {
    state.contacts = body.ids.map((id) => state.contacts.find((c) => c.id === id));
    return send(res, 200, state.contacts);
  }
  if ((m = path.match(/^\/v1\/owner\/contacts\/([0-9a-f-]{36})$/))) {
    const index = state.contacts.findIndex((c) => c.id === m[1]);
    if (index < 0) return error(res, 404, "Contact not found");
    if (method === "DELETE") return (state.contacts.splice(index, 1), send(res, 204));
    state.contacts[index] = F.supportContact(m[1], body);
    return send(res, 200, state.contacts[index]);
  }
  if (path === "/v1/owner/dashboard") {
    const [from, to] = ["first_day", "last_day"].map((k) => url.searchParams.get(k));
    if (from && from > to) return error(res, 422, "The first day must not be after the last day");
    const count = from
      ? (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1
      : Number(url.searchParams.get("days") || 30);
    const last = to || F.NOW.slice(0, 10);
    return send(res, 200, F.ownerDashboard(count, last, state.ownerPresses));
  }
  if (method === "POST" && path === "/v1/auth/logout-all") {
    for (const [key, owner] of state.tokens) if (owner === email) state.tokens.delete(key);
    return send(res, 204);
  }
  if (method === "POST" && path === "/v1/auth/logout")
    return (state.tokens.delete(token), send(res, 204));
  if (method === "POST" && path === "/v1/auth/email-verification/request") {
    return send(res, 202, {
      message: "If your email is not yet verified, a new link has been sent.",
      status: "accepted",
    });
  }
  if (method === "GET" && path === "/v1/me") {
    const account = F.account(email);
    if (!account.has_password && !u.telegramLinked) account.identities = [];
    return send(res, 200, account);
  }
  if (method === "DELETE" && path === "/v1/me") {
    if (email === F.TELEGRAM_ACCOUNT) {
      if (body?.confirm !== "DELETE")
        return error(res, 422, "Type DELETE to confirm", "confirmation_required");
      if (state.signInTooOld)
        return error(
          res,
          403,
          "Sign in again with Telegram, then confirm within 15 minutes",
          "reauthentication_required",
        );
    } else if (body?.password !== F.PASSWORD)
      return error(res, 403, "Password is incorrect", "wrong_password");
    state.users.delete(email);
    for (const [key, owner] of state.tokens) if (owner === email) state.tokens.delete(key);
    return send(res, 204);
  }
  if (path === "/v1/me/profile") {
    if (method === "PATCH") Object.assign(u.profile, body, { updated_at: F.NOW });
    return send(res, 200, u.profile);
  }
  if (method === "GET" && path === "/v1/me/export") {
    return send(res, 200, {
      account: F.account(email),
      profile: u.profile,
      preferences: u.preferences,
    });
  }
  if (path === "/v1/me/preferences") {
    if (method === "GET") return send(res, 200, u.preferences);
    if (u.preferences.length >= 5)
      return error(res, 409, "At most 5 preference profiles are allowed");
    const created = F.preference(
      `00000000-0000-4000-d000-${String(++state.seq).padStart(12, "0")}`,
      body ?? {},
      {
        isDefault: u.preferences.length === 0 || Boolean(body?.make_default),
      },
    );
    u.preferences.push(created);
    return send(res, 201, created);
  }
  if ((m = path.match(/^\/v1\/me\/preferences\/([0-9a-f-]{36})(?:\/(\w+))?$/))) {
    const pref = u.preferences.find((p) => p.id === m[1]);
    if (!pref) return error(res, 404, "Preference profile not found");
    const action = m[2];
    if (!action && method === "GET") return send(res, 200, pref);
    if (!action && method === "PUT") {
      Object.assign(
        pref,
        F.preference(pref.id, body, { isDefault: pref.is_default, version: pref.version + 1 }),
      );
      return send(res, 200, pref);
    }
    if (!action && method === "DELETE") {
      u.preferences = u.preferences.filter((p) => p !== pref);
      if (pref.is_default && u.preferences[0]) u.preferences[0].is_default = true;
      return send(res, 204);
    }
    if (action === "activate" || action === "deactivate") {
      pref.is_active = action === "activate";
      pref.matching = F.matching(pref.is_active ? "stale" : "inactive");
      return send(res, 200, pref);
    }
    if (action === "default") {
      for (const p of u.preferences) p.is_default = p === pref;
      return send(res, 200, pref);
    }
    if (action === "places" && method === "POST") {
      const areas = body.places.filter((p) => p.length > 2);
      const codes = body.places.filter((p) => p.length === 2);
      const c = pref.criteria;
      c.countries = [...new Set([...(c.countries ?? []), ...codes])];
      c.remote_areas = [...new Set([...(c.remote_areas ?? []), ...areas])];
      pref.version += 1;
      pref.matching = F.matching("stale");
      return send(res, 200, pref);
    }
    if (action === "recalculate") {
      pref.matching = F.matching("current");
      return send(res, 200, {
        preference_id: pref.id,
        mode: "full",
        evaluated: 25,
        stored: 4,
        shown: 4,
        removed: 0,
        matching: pref.matching,
      });
    }
  }
  if (method === "POST" && path === "/v1/me/matches/visit") {
    if (body.seen_through) u.visits = (u.visits ?? 0) + 1;
    return send(res, 204);
  }
  // A test decides what is new with /__mock/new-matches; before that it is a first visit.
  const allNew = shownTo(req, F.JOBS.slice(4, 4 + (u.newMatches ?? 0))).map((j, i) =>
    F.recommendation(j, 95 - i),
  );
  if (method === "GET" && path === "/v1/me/recommendations/new") {
    if (state.failNewMatches) return error(res, 500, "Internal Server Error");
    const limit = Number(url.searchParams.get("limit") || 5);
    const { slice, next } = page(allNew, url, limit);
    return send(res, 200, {
      since: u.newMatches === undefined ? null : F.NOW,
      total: allNew.length,
      items: slice,
      next_cursor: next,
      limit,
      seen_through: F.NOW,
    });
  }
  const inPlace = ({ job }, place) => {
    const at = job.remote_eligibility;
    if (place === "worldwide") return at?.scope === "worldwide";
    return (
      job.country_code === place || (at?.countries ?? []).concat(at?.regions ?? []).includes(place)
    );
  };
  const ranked = () =>
    shownTo(
      req,
      F.JOBS.slice(0, 4).filter((j) => j.status !== "closed"),
    ).map((j, i) => F.recommendation(j, 90 - i * 15));
  if (method === "GET" && path === "/v1/me/recommendations/places") {
    if (state.failPlaces) return error(res, 500, "Internal Server Error");
    const pref =
      u.preferences.find((p) => p.id === url.searchParams.get("preference_id")) ?? u.preferences[0];
    const all = [...allNew, ...ranked()];
    return send(
      res,
      200,
      F.places(pref, (place) => all.filter((r) => inPlace(r, place)).length),
    );
  }
  if (method === "GET" && path === "/v1/me/recommendations") {
    if (!u.preferences.length) return error(res, 404, "No preference profile; create one first");
    const pref =
      u.preferences.find((p) => p.id === url.searchParams.get("preference_id")) ?? u.preferences[0];
    const known = ranked();
    const above = Number(url.searchParams.get("without_new") || 0);
    // The same slow question about what is new stops both.
    if (above && state.failNewMatches) return error(res, 500, "Internal Server Error");
    const scored = [...allNew.slice(above), ...known];
    const min = Number(url.searchParams.get("min_score") || 0);
    const categories = url.searchParams.getAll("category");
    const chosen = url.searchParams.getAll("place");
    const days = Number(url.searchParams.get("posted_within_days") || 0);
    const wanted = url.searchParams.get("wanted") === "true";
    const items = scored.filter(
      (r) =>
        !(wanted && marked(u, "not_interested", r.job)) &&
        F.postedWithin(r.job, days) &&
        r.score >= min &&
        (!categories.length || categories.includes(r.category)) &&
        (!chosen.length || chosen.some((place) => inPlace(r, place))),
    );
    if (url.searchParams.get("sort") === "posted") items.sort(newestFirst);
    return send(res, 200, {
      items,
      next_cursor: null,
      limit: 20,
      sort: url.searchParams.get("sort") || "score",
      preference_id: pref.id,
      matching: pref.matching,
    });
  }
  if (
    handleDocuments(
      u,
      method,
      path,
      url,
      body,
      (status, payload) => send(res, status, payload),
      (status, detail) => error(res, status, detail),
    ) !== false
  )
    return;
  if (
    handlePrep(
      u,
      method,
      path,
      url,
      body,
      (status, payload) => send(res, status, payload),
      (status, detail) => error(res, status, detail),
    ) !== false
  )
    return;
  if (
    handleCandidate(
      u,
      method,
      path,
      url,
      body?.raw ? undefined : body,
      body?.raw,
      req.headers,
      (status, payload) => send(res, status, payload),
      (status, detail) => error(res, status, detail),
    ) !== false
  )
    return;
  if (
    handleApplications(
      u,
      method,
      path,
      url,
      body,
      (status, payload) => send(res, status, payload),
      (status, detail) => error(res, status, detail),
    )
  )
    return;
  if (path === "/v1/me/saved-searches") {
    if (method === "GET") return send(res, 200, u.searches);
    if (method === "POST") {
      if (u.searches.some((s) => s.name === body.name))
        return error(res, 409, "You already have a saved search with this name");
      const created = {
        id: `00000000-0000-4000-8000-0000005ea${String(u.searches.length + 1).padStart(3, "0")}`,
        name: body.name,
        query: body.query,
        alerts_enabled: body.alerts_enabled ?? true,
        created_at: F.NOW,
        updated_at: F.NOW,
      };
      u.searches.unshift(created);
      return send(res, 201, created);
    }
  }
  if ((m = path.match(/^\/v1\/me\/saved-searches\/([0-9a-f-]{36})$/))) {
    const found = u.searches.find((s) => s.id === m[1]);
    if (!found) return error(res, 404, "Saved search not found");
    if (method === "PATCH") return send(res, 200, Object.assign(found, body));
    if (method === "DELETE") {
      u.searches = u.searches.filter((s) => s !== found);
      return send(res, 204);
    }
  }
  if (method === "GET" && path === "/v1/me/saved-jobs") {
    const days = Number(url.searchParams.get("posted_within_days") || 0);
    const items = [...u.saved.values()]
      .filter((saved) => F.postedWithin(saved.job, days))
      .map((saved) => ({ ...saved, job: labelled(u, saved.job) }))
      .filter(({ job }) => {
        const words = (url.searchParams.get("q") || "").toLowerCase();
        const offered = url.searchParams.get("offered");
        if (offered && String(job.availability === "active") !== offered) return false;
        return [job.title, job.company?.name, job.location_text, ...job.skills]
          .join("\n")
          .toLowerCase()
          .includes(words);
      });
    if (url.searchParams.get("sort") === "posted") items.sort(newestFirst);
    return send(res, 200, { items, next_cursor: null, limit: 100 });
  }
  if ((m = path.match(/^\/v1\/me\/saved-jobs\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    if (!found) return error(res, 404, "Job not found");
    if (method === "PUT") {
      if (!u.saved.has(found.id)) u.saved.set(found.id, { job: found, saved_at: F.NOW });
      return send(res, 200, u.saved.get(found.id));
    }
    if (method === "DELETE") return (u.saved.delete(found.id), send(res, 204));
    return u.saved.has(found.id)
      ? send(res, 200, u.saved.get(found.id))
      : error(res, 404, "Saved job not found");
  }
  if (path === "/v1/me/viewed-jobs") {
    if (method === "DELETE") return (u.viewed.clear(), send(res, 204));
    const all = [...u.viewed.values()].reverse().map(({ job }) => listedMark(u, job, "viewed_at"));
    const limit = Number(url.searchParams.get("limit") || 20);
    const { slice, next } = page(all, url, limit);
    return send(res, 200, { items: slice, next_cursor: next, limit, total: all.length });
  }
  if ((m = path.match(/^\/v1\/me\/viewed-jobs\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    if (state.failHide) return error(res, 503, "SCREED is busy. Please try again.");
    if (method === "PUT" && !found) return error(res, 404, "Job not found");
    u.viewed.delete(m[1]);
    if (method === "PUT") u.viewed.set(found.id, { job: found });
    return send(res, 204);
  }
  if (path === "/v1/me/not-interested-jobs") {
    if (method === "DELETE") return (u.not_interested.clear(), send(res, 204));
    const all = [...u.not_interested.values()]
      .reverse()
      .map(({ job }) => listedMark(u, job, "not_interested_at"));
    const limit = Number(url.searchParams.get("limit") || 20);
    const { slice, next } = page(all, url, limit);
    return send(res, 200, { items: slice, next_cursor: next, limit, total: all.length });
  }
  if ((m = path.match(/^\/v1\/me\/not-interested-jobs\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    if (state.failHide) return error(res, 503, "SCREED is busy. Please try again.");
    if (method === "DELETE") return (u.not_interested.delete(m[1]), send(res, 204));
    if (!found) return error(res, 404, "Job not found");
    if (method === "PUT") u.not_interested.set(found.id, { job: found });
    return send(res, 200, { not_interested: u.not_interested.has(found.id) });
  }
  if (path === "/v1/me/hidden-jobs") {
    if (method === "DELETE") return (u.hidden.clear(), send(res, 204));
    const all = [...u.hidden.values()].reverse().map(({ job }) => listedMark(u, job, "hidden_at"));
    const limit = Number(url.searchParams.get("limit") || 20);
    const { slice, next } = page(all, url, limit);
    return send(res, 200, { items: slice, next_cursor: next, limit, total: all.length });
  }
  if ((m = path.match(/^\/v1\/me\/hidden-jobs\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    if (state.failHide) return error(res, 503, "SCREED is busy. Please try again.");
    if (method === "DELETE") return (u.hidden.delete(m[1]), send(res, 204));
    if (!found) return error(res, 404, "Job not found");
    if (method === "PUT") u.hidden.set(found.id, { job: found });
    return send(res, 200, { hidden: u.hidden.has(found.id) });
  }
  if ((m = path.match(/^\/v1\/me\/matches\/([0-9a-f-]{36})$/))) {
    const found = F.findJob(m[1]);
    if (!u.preferences.length) return error(res, 404, "No preference profile; create one first");
    return found
      ? send(res, 200, F.matchDetail(found, u.preferences[0].id))
      : error(res, 404, "Job not found");
  }
  if (path === "/v1/me/notifications/settings") {
    if (method === "PATCH") {
      if (body.enabled && !u.telegramLinked)
        return error(res, 409, "Link Telegram before enabling alerts", "no_active_channel");
      for (const [key, value] of Object.entries(body))
        u.alerts[key] = value ?? F.alertSettings()[key];
      if (!u.alerts.timezone) u.alerts.timezone = "UTC";
    }
    return send(res, 200, u.alerts);
  }
  if (method === "POST" && path === "/v1/me/notifications/pause") {
    u.alerts.paused_until = body.until;
    return send(res, 200, u.alerts);
  }
  if (method === "POST" && path === "/v1/me/notifications/resume") {
    u.alerts.paused_until = null;
    return send(res, 200, u.alerts);
  }
  if (method === "GET" && path === "/v1/me/notifications") {
    const items = u.telegramLinked
      ? [F.notification(2, "job_updated", ["salary"]), F.notification(1)]
      : [];
    return send(res, 200, { items, next_cursor: null, limit: 20 });
  }
  if (path === "/v1/me/telegram") {
    if (method === "DELETE") {
      if (!F.account(email).has_password)
        return error(
          res,
          409,
          "Telegram is the only way to sign in to this account, so it cannot be disconnected.",
          "only_sign_in_method",
        );
      return ((u.telegramLinked = false), send(res, 204));
    }
    return send(res, 200, {
      ...F.telegramStatus(u.telegramLinked),
      configured: state.telegramConfigured,
    });
  }
  if (method === "POST" && path === "/v1/me/telegram/link") {
    if (!state.telegramConfigured)
      return error(res, 503, "Telegram is not configured on this server");
    const code = `test-code-${++state.seq}`;
    return send(res, 201, {
      code,
      deep_link: `https://t.me/screed_test_bot?start=${code}`,
      expires_at: new Date(Date.now() + state.linkTtlMs).toISOString(),
    });
  }
  return error(res, 404, "Not Found");
});

server.listen(PORT, "127.0.0.1", () => console.log(`mock SCREED API on http://127.0.0.1:${PORT}`));
