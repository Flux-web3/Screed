import { describe, expect, it } from "vitest";

import {
  adminCookieOptions,
  adminPageHref,
  adminUiEnabled,
  catalogueQuery,
  coverageQuery,
  offsetParam,
  percent,
  plausibleAdminToken,
  qualityQuery,
  readinessQuery,
  runsQuery,
} from "@/lib/admin";
import { errorFromBody } from "@/lib/api/errors";
import { followUps, isoToLocalInput, localInputToIso, rateText } from "@/lib/applications";
import { clientAddressHeaders, csrfOk, proxyDecision, requestOrigin } from "@/lib/bff";
import { productionConfigProblems } from "@/lib/config";
import { formatDate, freshness, locationText, salaryText } from "@/lib/format";
import { safeNext, withQuery } from "@/lib/navigation";
import { formFromProfile, payloadFromForm, splitList } from "@/lib/preferences";
import { hasFilters, jobQuery, pageHref, savedSearchQuery, searchHref } from "@/lib/search";
import { clearSession, sessionCookieOptions, sessionTokens, startSession } from "@/lib/session";
import { applyTheme, contrastRatio, routeForStartParam } from "@/lib/telegram";

describe("format", () => {
  it("shows salary only when currency and an amount are known", () => {
    const base = { annual_min: null, annual_max: null };
    expect(salaryText(null)).toBeNull();
    expect(
      salaryText({ ...base, min: "100", max: null, currency: null, period: "year" }),
    ).toBeNull();
    expect(
      salaryText({
        ...base,
        min: "1200000.00",
        max: "1800000.00",
        currency: "ngn",
        period: "month",
      }),
    ).toBe("NGN 1,200,000–1,800,000 / month");
    expect(salaryText({ ...base, min: "50000", max: null, currency: "USD", period: null })).toBe(
      "USD from 50,000",
    );
    expect(salaryText({ ...base, min: null, max: "90000", currency: "USD", period: "year" })).toBe(
      "USD up to 90,000 / year",
    );
    expect(
      salaryText({ ...base, min: "70000", max: "70000", currency: "EUR", period: "year" }),
    ).toBe("EUR 70,000 / year");
  });

  it("location falls back from text to city and country, else unknown", () => {
    expect(locationText({ location_text: "Lagos, Nigeria", city: "x", country_code: "NG" })).toBe(
      "Lagos, Nigeria",
    );
    expect(locationText({ location_text: null, city: "Lagos", country_code: "NG" })).toBe(
      "Lagos, NG",
    );
    expect(locationText({ location_text: null, city: null, country_code: null })).toBeNull();
  });

  it("freshness uses the source publication date only", () => {
    const now = new Date("2026-12-19T09:00:00Z");
    expect(freshness(null, now)).toBeNull();
    expect(freshness("2026-12-19T01:00:00Z", now)).toBe("Posted today");
    expect(freshness("2026-12-18T08:00:00Z", now)).toBe("Posted yesterday");
    expect(freshness("2026-12-09T08:00:00Z", now)).toBe("Posted 10 days ago");
    expect(freshness("2027-01-01T00:00:00Z", now)).toBeNull();
    expect(formatDate("2027-01-31T23:59:00Z")).toBe("31 Jan 2027");
    expect(formatDate("garbage")).toBeNull();
  });
});

describe("search params", () => {
  it("keeps valid filters and drops invalid ones", () => {
    const query = jobQuery({
      q: "  engineer ",
      work_mode: ["remote", "moon"],
      seniority: "senior",
      country: ["ng", "Nigeria"],
      salary_min: "50000",
      currency: "usd",
      posted_within_days: "7",
      sort: "salary",
      unknown: "x",
      cursor: "abc",
    });
    expect(query.get("q")).toBe("engineer");
    expect(query.getAll("work_mode")).toEqual(["remote"]);
    expect(query.getAll("country")).toEqual(["NG"]);
    expect(query.get("currency")).toBe("USD");
    expect(query.get("posted_within_days")).toBe("7");
    expect(query.get("sort")).toBe("salary");
    expect(query.has("unknown")).toBe(false);
    expect(query.get("limit")).toBe("20");
  });

  it("sorts by salary only within one currency, which needs no minimum", () => {
    const sorted = jobQuery({ sort: "salary", currency: "ngn" });
    expect([sorted.get("sort"), sorted.get("currency")]).toEqual(["salary", "NGN"]);
    expect(hasFilters(sorted)).toBe(false);
    expect(jobQuery({ sort: "salary" }).has("sort")).toBe(false); // the API refuses it
    expect(jobQuery({ currency: "NGN" }).has("currency")).toBe(false);
  });

  it("requires a currency for a salary filter and ignores bad numbers", () => {
    expect(jobQuery({ salary_min: "5000" }).has("salary_min")).toBe(false);
    expect(jobQuery({ salary_min: "-5", currency: "USD" }).has("salary_min")).toBe(false);
    expect(jobQuery({ posted_within_days: "2" }).has("posted_within_days")).toBe(false);
  });

  it("builds pagination links with the opaque cursor and without the page size", () => {
    const query = jobQuery({ q: "x", cursor: "old" });
    expect(pageHref("/jobs", query, "next")).toBe("/jobs?q=x&cursor=next");
    expect(pageHref("/jobs", query, null)).toBe("/jobs?q=x");
    expect(hasFilters(jobQuery({ sort: "recent" }))).toBe(false);
    expect(hasFilters(jobQuery({ q: "x" }))).toBe(true);
  });
});

describe("BFF proxy rules", () => {
  it("allows only known paths and never admin endpoints", () => {
    expect(proxyDecision(["me", "preferences"], "POST")).toEqual({
      allowed: true,
      authenticated: true,
    });
    expect(proxyDecision(["jobs"], "GET")).toEqual({ allowed: true, authenticated: false });
    expect(proxyDecision(["jobs"], "POST")).toEqual({ allowed: false, status: 405 });
    // Visitors may count a press; a signed-in one is named to the API if there is a session.
    const clicks = ["jobs", "00000000-0000-4000-8000-000000000001", "clicks"];
    expect(proxyDecision(clicks, "POST")).toEqual({
      allowed: true,
      authenticated: false,
      session: "optional",
    });
    expect(proxyDecision(clicks, "GET").allowed).toBe(false);
    expect(proxyDecision(["owner", "dashboard"], "GET").allowed).toBe(false);
    expect(proxyDecision(["owner", "contacts", "order"], "PUT")).toEqual({
      allowed: true,
      authenticated: true,
    });
    expect(proxyDecision(["admin", "overview"], "GET")).toEqual({ allowed: false, status: 404 });
    expect(proxyDecision(["auth", "login"], "POST")).toEqual({ allowed: false, status: 404 });
    expect(proxyDecision(["auth", "password-reset", "request"], "POST")).toEqual({
      allowed: true,
      authenticated: false,
    });
    expect(proxyDecision(["auth", "email-verification", "request"], "POST")).toEqual({
      allowed: true,
      authenticated: true,
    });
    expect(proxyDecision(["me", "..", "admin"], "GET")).toEqual({ allowed: false, status: 404 });
    expect(proxyDecision(["me", "%2e%2e"], "GET")).toEqual({ allowed: false, status: 404 });
    expect(proxyDecision(["telegram", "webhook"], "POST")).toEqual({ allowed: false, status: 404 });
    const job = "0b6b2e9e-8f43-4c55-9a51-0f2f4c1d3e6a";
    expect(proxyDecision(["jobs", job, "report"], "POST")).toEqual({
      allowed: true,
      authenticated: true,
    });
    expect(proxyDecision(["jobs", job, "report"], "GET")).toEqual({ allowed: false, status: 404 });
    expect(proxyDecision(["jobs", "x", "report"], "POST")).toEqual({ allowed: false, status: 404 });
  });

  it("converts search filters to a saved-search query and back", () => {
    const query = new URLSearchParams(
      "q=designer&country=DE&work_mode=remote&work_mode=hybrid&salary_min=50000&currency=EUR&sort=recent",
    );
    const saved = savedSearchQuery(query);
    expect(saved).toEqual({
      q: "designer",
      countries: ["DE"],
      work_modes: ["remote", "hybrid"],
      salary_min: 50000,
      currency: "EUR",
    });
    const back = new URL(searchHref(saved), "https://x.test").searchParams;
    expect(back.getAll("work_mode")).toEqual(["remote", "hybrid"]);
    expect(back.get("country")).toBe("DE");
    expect(searchHref({})).toBe("/jobs");
  });

  it("requires same origin and the CSRF header for mutations", () => {
    const origin = "https://screed.example";
    const headers = (values: Record<string, string>) => new Headers(values);
    expect(csrfOk("GET", headers({}), origin)).toBe(true);
    expect(csrfOk("POST", headers({ origin }), origin)).toBe(false);
    expect(csrfOk("POST", headers({ origin, "x-screed-csrf": "1" }), origin)).toBe(true);
    expect(
      csrfOk("POST", headers({ origin: "https://evil.example", "x-screed-csrf": "1" }), origin),
    ).toBe(false);
    expect(
      csrfOk("DELETE", headers({ "x-screed-csrf": "1", "sec-fetch-site": "same-origin" }), origin),
    ).toBe(true);
    expect(
      csrfOk("DELETE", headers({ "x-screed-csrf": "1", "sec-fetch-site": "cross-site" }), origin),
    ).toBe(false);
    expect(csrfOk("PATCH", headers({ "x-screed-csrf": "1" }), origin)).toBe(false);
  });

  it("derives the public origin behind a proxy", () => {
    expect(
      requestOrigin("http://internal:3000/api/x", new Headers({ host: "internal:3000" })),
    ).toBe("http://internal:3000");
    const forwarded = new Headers({
      host: "internal:3000",
      "x-forwarded-host": "screed.example",
      "x-forwarded-proto": "https",
    });
    expect(requestOrigin("http://internal:3000/api/x", forwarded, true)).toBe(
      "https://screed.example",
    );
    // Without a trusted proxy a client cannot choose the origin it is checked against.
    expect(requestOrigin("http://internal:3000/api/x", forwarded)).toBe("http://internal:3000");
  });

  it("accepts any configured allowed origin", () => {
    const h = new Headers({ origin: "https://screed.example", "x-screed-csrf": "1" });
    expect(csrfOk("POST", h, ["http://internal:3000", "https://screed.example"])).toBe(true);
    expect(csrfOk("POST", h, ["http://internal:3000"])).toBe(false);
  });

  it("refuses unsafe production configuration and names variables only", () => {
    const safe = {
      NODE_ENV: "production",
      NEXT_PUBLIC_SITE_URL: "https://screed.example",
      SCREED_API_URL: "http://screed-api:10000",
    };
    expect(productionConfigProblems(safe)).toEqual([]);
    expect(productionConfigProblems({ NODE_ENV: "development" })).toEqual([]);
    const unsafe = productionConfigProblems({
      NODE_ENV: "production",
      NEXT_PUBLIC_SITE_URL: "http://screed.example",
      SCREED_COOKIE_SECURE: "false",
    });
    expect(unsafe).toHaveLength(3);
    expect(unsafe.join(" ")).not.toContain("screed.example");
    expect(
      productionConfigProblems({
        NEXT_PUBLIC_SITE_URL: "http://screed.example",
        NODE_ENV: "production",
        SCREED_LOCAL_TEST_MODE: "true",
      }),
    ).toEqual([]);
    const shortRelay = productionConfigProblems({
      ...safe,
      SCREED_CLIENT_IP_RELAY_SECRET: "short",
    });
    expect(shortRelay).toEqual([
      "SCREED_CLIENT_IP_RELAY_SECRET must be at least 32 characters when set",
    ]);
  });

  it("names the visitor to the API, with the relay secret only when configured", () => {
    expect(clientAddressHeaders(null, "s".repeat(40))).toEqual({});
    expect(clientAddressHeaders("198.51.100.7", null)).toEqual({
      "X-Forwarded-For": "198.51.100.7",
    });
    expect(clientAddressHeaders("198.51.100.7", "s".repeat(40))).toEqual({
      "X-Forwarded-For": "198.51.100.7",
      "X-Screed-Client-IP": "198.51.100.7",
      "X-Screed-Relay-Secret": "s".repeat(40),
    });
  });
});

describe("session cookie", () => {
  it("is HttpOnly and Lax on the website; None + Secure + Partitioned in the Mini App", () => {
    const web = sessionCookieOptions("2027-01-01T00:00:00Z");
    expect(web).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    expect(web.expires?.toISOString()).toBe("2027-01-01T00:00:00.000Z");
    const mini = sessionCookieOptions("2027-01-01T00:00:00Z", { miniApp: true });
    expect(mini).toMatchObject({
      httpOnly: true,
      sameSite: "none",
      secure: true,
      partitioned: true,
    });
  });

  const session = { access_token: "tok/1", expires_at: "2027-01-01T00:00:00Z" };
  const cookies = (write: (headers: Headers) => void) => {
    const headers = new Headers({ "Set-Cookie": "other=1" });
    write(headers);
    const [other, ...rest] = headers.getSetCookie();
    expect(other).toBe("other=1");
    return rest;
  };

  it("clears the website cookie and the Mini App cookie, each with its own attributes", () => {
    const [web, mini, ...more] = cookies(clearSession);
    expect(more).toEqual([]);
    expect(web).toMatch(/^screed_session=; Path=\/; .*Max-Age=0;.* SameSite=Lax$/);
    expect(mini).toMatch(
      /^screed_session=; Path=\/; .*Max-Age=0; Secure; HttpOnly; SameSite=None; Partitioned$/,
    );
  });

  it("signing in clears the other kind first, then sets its own", () => {
    const mini = cookies((headers) => startSession(headers, session, { miniApp: true }));
    expect(mini).toHaveLength(2);
    expect(mini[0]).toMatch(/Max-Age=0;.*SameSite=Lax$/);
    expect(mini[1]).toMatch(/^screed_session=tok%2F1; .*SameSite=None; Partitioned$/);
    const web = cookies((headers) => startSession(headers, session));
    expect(web).toHaveLength(2);
    expect(web[0]).toMatch(/Max-Age=0;.*SameSite=None; Partitioned$/);
    expect(web[1]).toMatch(/^screed_session=tok%2F1; .*SameSite=Lax$/);
    expect(web[1]).not.toContain("Max-Age");
  });

  it("finds every session token in a request, ignoring other and broken cookies", () => {
    expect(sessionTokens(null)).toEqual([]);
    expect(
      sessionTokens("a=1; screed_session=one; screed_session=tok%2F2; screed_session=one"),
    ).toEqual(["one", "tok/2"]);
    expect(sessionTokens("screed_session=%E0%A4%A; screed_session=; xscreed_session=no")).toEqual(
      [],
    );
  });
});

describe("navigation", () => {
  it.each([
    [undefined, "/dashboard"],
    ["/saved", "/saved"],
    ["//evil.example", "/dashboard"],
    ["https://evil.example", "/dashboard"],
    ["/\\evil.example", "/dashboard"],
    ["/api/auth/logout", "/dashboard"],
    [["/jobs", "/x"], "/jobs"],
  ])("safeNext(%s) = %s", (input, expected) => {
    expect(safeNext(input as string | string[] | undefined)).toBe(expected);
  });
});

describe("the address to come back to", () => {
  it.each([
    [undefined, "/applications"],
    [{}, "/applications"],
    [{ view: "list", status: undefined }, "/applications?view=list"],
    [
      { q: "R&D = ok", mode: ["remote", "hybrid"] },
      "/applications?q=R%26D+%3D+ok&mode=remote&mode=hybrid",
    ],
    [{ q: "x".repeat(600) }, "/applications"],
  ])("withQuery(%j) = %s", (params, expected) => {
    const address = withQuery("/applications", params);
    expect(address).toBe(expected);
    expect(safeNext(address)).toBe(expected);
  });

  it("cannot be led to another site by a parameter", () => {
    const address = withQuery("/login", { next: "//evil.example" });
    expect(new URL(address, "https://screed.example").host).toBe("screed.example");
  });
});

describe("follow-ups", () => {
  it("are grouped by date, without closed applications", () => {
    const now = new Date("2026-12-28T12:00:00Z");
    const app = (id: string, next_follow_up_at: string | null, status = "applied") => ({
      id,
      status,
      next_follow_up_at,
    });
    const groups = followUps(
      [
        app("late", "2026-12-28T11:59:00Z"),
        app("closed", "2026-12-28T10:00:00Z", "rejected"),
        app("soon", "2026-12-28T12:00:00Z", "interview"),
        app("later", "2027-01-04T12:00:00Z"),
        app("none", null),
        app("unsent", "2026-12-29T12:00:00Z", "started"),
      ],
      now,
    );
    expect(groups.map((g) => [g.title, g.overdue, g.items.map((a) => a.id)])).toEqual([
      ["Overdue", true, ["late"]],
      ["Next 7 days", false, ["soon", "unsent"]],
      ["Later", false, ["later"]],
    ]);
  });
});

describe("telegram", () => {
  it("maps start parameters to routes, never to arbitrary URLs", () => {
    expect(routeForStartParam(undefined)).toBe("/dashboard");
    expect(routeForStartParam("saved")).toBe("/saved");
    expect(routeForStartParam("applications")).toBe("/applications");
    expect(routeForStartParam("calendar")).toBe("/applications/calendar");
    expect(routeForStartParam("interviews")).toBe("/applications/interviews");
    expect(routeForStartParam("followups")).toBe("/applications/follow-ups");
    expect(routeForStartParam("alerts")).toBe("/notifications");
    expect(routeForStartParam("job_00000000-0000-4000-8000-000000000001")).toBe(
      "/jobs/00000000-0000-4000-8000-000000000001",
    );
    expect(routeForStartParam("job_../../admin")).toBe("/dashboard");
    expect(routeForStartParam("https://evil.example")).toBe("/dashboard");
  });

  const fakeRoot = () => {
    const set: Record<string, string> = {};
    const root = {
      style: {
        setProperty: (k: string, v: string) => (set[k] = v),
        removeProperty: (k: string) => delete set[k],
      },
      dataset: {} as Record<string, string>,
    };
    return { set, root: root as unknown as HTMLElement & { dataset: Record<string, string> } };
  };
  const app = (themeParams: Record<string, string>) => ({
    initData: "x",
    ready: () => {},
    colorScheme: "dark" as const,
    themeParams,
  });

  it("applies only well-formed theme colours", () => {
    const { set, root } = fakeRoot();
    applyTheme(app({ bg_color: "#101010", text_color: "red;}body{x" }), root);
    expect(set).toEqual({ "--tg-bg": "#101010" });
    expect(root.dataset.colorScheme).toBe("dark");
  });

  it("keeps SCREED colours where Telegram's would fail WCAG AA contrast", () => {
    expect(contrastRatio("#ffffff", "#000000")).toBeCloseTo(21, 0);
    expect(contrastRatio("#fff", "#5288c1")).toBeLessThan(4.5);
    const { set, root } = fakeRoot();
    applyTheme(
      app({
        bg_color: "#17212b",
        text_color: "#f5f5f5",
        link_color: "#2a5885",
        button_color: "#5288c1",
        button_text_color: "#ffffff",
      }),
      root,
    );
    expect(set).toEqual({ "--tg-bg": "#17212b", "--tg-text": "#f5f5f5" });
    const accessible = fakeRoot();
    applyTheme(
      app({
        bg_color: "#ffffff",
        link_color: "#1a5fb4",
        button_color: "#1c5a94",
        button_text_color: "#ffffff",
      }),
      accessible.root,
    );
    expect(accessible.set).toMatchObject({
      "--tg-link": "#1a5fb4",
      "--tg-button": "#1c5a94",
      "--tg-button-text": "#ffffff",
    });
  });
});

describe("preferences form", () => {
  it("splits, trims and de-duplicates lists", () => {
    expect(splitList(" a, b ,A,\n c ,,")).toEqual(["a", "b", "c"]);
  });

  it("round-trips a profile and leaves the alert score to the account when empty", () => {
    const payload = payloadFromForm({
      ...formFromProfile({
        id: "p",
        name: "Backend",
        is_default: true,
        is_active: true,
        version: 1,
        criteria: {
          titles: ["Backend Engineer"],
          salary: { minimum: "5000", currency: "USD", period: "month", strict: true },
        },
        notifications: { include_in_alerts: false, min_score: null },
        matching: { status: "current", computed_at: null, model_version: "m" },
        created_at: "x",
        updated_at: "x",
      }),
    });
    expect(payload.criteria.titles).toEqual(["Backend Engineer"]);
    expect(payload.criteria.salary).toEqual({
      minimum: "5000",
      currency: "USD",
      period: "month",
      strict: true,
    });
    expect(payload.notifications).toEqual({ include_in_alerts: false, min_score: null });
  });
});

describe("API errors", () => {
  it("keeps SCREED codes and summarises validation errors", () => {
    expect(errorFromBody(403, { detail: "No", code: "telegram_not_linked" })).toMatchObject({
      code: "telegram_not_linked",
      message: "No",
    });
    const validation = errorFromBody(422, { detail: [{ loc: ["body", "email"], msg: "invalid" }] });
    expect(validation.message).toBe("email: invalid");
    expect(errorFromBody(500, "<html>")).toMatchObject({ code: "server_error" });
  });
});

describe("operator console", () => {
  it("is off unless explicitly enabled", () => {
    expect(adminUiEnabled({})).toBe(false);
    expect(adminUiEnabled({ SCREED_ADMIN_UI_ENABLED: "1" })).toBe(false);
    expect(adminUiEnabled({ SCREED_ADMIN_UI_ENABLED: "true" })).toBe(true);
  });

  it("keeps the operator cookie HttpOnly, Strict and scoped to /admin", () => {
    const options = adminCookieOptions();
    expect(options).toMatchObject({ httpOnly: true, sameSite: "strict", path: "/admin" });
    expect(options.maxAge).toBe(8 * 60 * 60);
    expect(adminCookieOptions(0).maxAge).toBe(0);
  });

  it("accepts only plausible bearer tokens", () => {
    expect(plausibleAdminToken("a".repeat(16))).toBe(true);
    expect(plausibleAdminToken("short")).toBe(false);
    expect(plausibleAdminToken("has space in the token value")).toBe(false);
    expect(plausibleAdminToken("x".repeat(513))).toBe(false);
    expect(plausibleAdminToken(42)).toBe(false);
  });

  it("passes only known filters to the API", () => {
    const q = readinessQuery({
      state: "awaiting_approval",
      family: "evil",
      kind: "live",
      enabled: "maybe",
      offset: "30",
    });
    expect(Object.fromEntries(q)).toEqual({
      limit: "25",
      state: "awaiting_approval",
      kind: "live",
      offset: "25",
    });
    expect(
      Object.fromEntries(catalogueQuery({ category: "africa", permission: "evil", stage: "9" })),
    ).toEqual({ category: "africa" });
    expect(offsetParam({ offset: "-5" })).toBe(0);
    expect(offsetParam({ offset: "abc" })).toBe(0);
    expect(coverageQuery({ source_key: "Robert'); DROP", include_closed: "true" }).toString()).toBe(
      "include_closed=true",
    );
    expect(qualityQuery({ days: "9999" }).get("days")).toBe("30");
    expect(qualityQuery({ days: "7", source_key: "jobicy" }).toString()).toBe(
      "days=7&source_key=jobicy",
    );
    expect(Object.fromEntries(runsQuery({ status: "failed" }))).toEqual({
      limit: "26",
      status: "failed",
      offset: "0",
    });
  });

  it("builds page links without the page size", () => {
    const query = new URLSearchParams({ limit: "25", state: "enabled", offset: "0" });
    expect(adminPageHref("/admin/sources", query, 25)).toBe(
      "/admin/sources?state=enabled&offset=25",
    );
    expect(adminPageHref("/admin/sources", query, 0)).toBe("/admin/sources?state=enabled");
  });

  it("never invents a percentage", () => {
    expect(percent(0.5)).toBe("50.0%");
    expect(percent(null)).toBe("—");
    expect(percent(undefined)).toBe("—");
  });

  it("the public proxy never forwards admin paths", () => {
    for (const path of ["admin/coverage", "admin/sources/readiness", "admin/coverage/quality"]) {
      expect(proxyDecision(path.split("/"), "GET").allowed).toBe(false);
    }
  });
});

describe("applications", () => {
  it("never shows a percentage the API withheld", () => {
    expect(rateText({ value: null, reason: "needs at least 5 applications" })).toBe(
      "Not enough data (needs at least 5 applications)",
    );
    expect(rateText({ value: 0.3333, reason: null })).toBe("33.3%");
  });

  it("round-trips datetime-local values through ISO", () => {
    const iso = localInputToIso("2027-01-05T14:30");
    expect(iso).not.toBeNull();
    expect(isoToLocalInput(iso)).toBe("2027-01-05T14:30");
    expect(localInputToIso("")).toBeNull();
    expect(isoToLocalInput(null)).toBe("");
  });

  it("keeps extra fields of an error body", () => {
    const error = errorFromBody(409, {
      detail: "You already track an application for this job",
      code: "already_tracked",
      existing_application_id: "abc",
    });
    expect(error.code).toBe("already_tracked");
    expect(error.extra.existing_application_id).toBe("abc");
  });
});
