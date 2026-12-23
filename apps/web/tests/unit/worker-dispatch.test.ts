import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { handleScheduledDispatch, parseOccurrence, type Dependencies } from "@/lib/worker-dispatch";

const ID = "schx_def456";
const TITLE = `Scheduled worker (Vercel schedule ${ID})`;
// Shaped like the real ones, assembled here so no scanner mistakes them for real.
const TOKEN = ["ghs", "TESTONLYFIRST".repeat(3)].join("_");
const SECOND_TOKEN = ["ghs", "12345_TESTONLY.SECOND-token.format"].join("_");
const IDENTITY = ["eyTESTONLY", "identity", "signature"].join(".");
const SECRETS = [TOKEN, SECOND_TOKEN, IDENTITY];
const NOW = "2026-12-23T08:07:12.000Z";
const HOUR = 3_600_000;

const scheduled = (changes: Record<string, string | null> = {}) => {
  const headers = new Headers({
    "ce-type": "com.vercel.schedule.v1beta",
    "ce-id": ID,
    "ce-vssschedulename": "production-worker",
    "ce-vssschedulesource": "static",
    "ce-vssscheduledat": "2026-12-23T08:00:00.000Z",
    "x-vercel-oidc-token": IDENTITY,
  });
  for (const [name, value] of Object.entries(changes)) {
    if (value === null) headers.delete(name);
    else headers.set(name, value);
  }
  return headers;
};

type Step = { status: number; body?: unknown; headers?: Record<string, string> } | "timeout";
type Call = { method: string; url: string; init: RequestInit };
type Script = { tokens?: Step[]; lists?: Step[]; dispatches?: Step[] };

/** Vercel Connect and GitHub as a script: answers for each kind of call, in order. */
function github(script: Script, env: Dependencies["env"] = {}) {
  const calls: Call[] = [];
  const lines: string[] = [];
  const sleeps: number[] = [];
  const unexpected: string[] = [];
  const tokens = [...(script.tokens ?? [issued(TOKEN)])];
  const lists = [...(script.lists ?? [])];
  const dispatches = [...(script.dispatches ?? [])];
  const overrides: Partial<Dependencies> = {
    env: {
      VERCEL_ENV: "production",
      SCREED_WORKER_TRIGGER_ENABLED: "true",
      SCREED_WORKER_GITHUB_CONNECTOR: "github/screed-worker",
      ...env,
    },
    now: () => new Date(NOW),
    sleep: async (ms) => void sleeps.push(ms),
    log: (line) => void lines.push(line),
    fetch: async (input, init = {}) => {
      const method = init.method ?? "GET";
      calls.push({ method, url: String(input), init });
      const step = String(input).startsWith(CONNECT)
        ? tokens.shift()
        : method === "POST"
          ? dispatches.shift()
          : (lists.shift() ?? noRuns);
      if (step === undefined) {
        unexpected.push(String(input));
        throw new Error("unexpected call");
      }
      if (step === "timeout") {
        throw new DOMException(`timed out ${SECRETS.join(" ")}`, "TimeoutError");
      }
      const body = step.body === undefined ? null : JSON.stringify(step.body);
      return new Response(body, { status: step.status, headers: step.headers });
    },
  };
  return {
    calls,
    lines,
    sleeps,
    tokenRequests: () => calls.filter((call) => call.url.startsWith(CONNECT)),
    toGitHub: () => calls.filter((call) => !call.url.startsWith(CONNECT)),
    posts: () => calls.filter((call) => call.url.endsWith("/dispatches")),
    run: async (headers = scheduled()) => {
      const response = await handleScheduledDispatch(headers, overrides);
      const body = await response.json();
      const text = lines.join("\n");
      // Every scenario in this file: no surplus call, and no credential in a log or a reply.
      expect(unexpected).toEqual([]);
      const seen = [text, JSON.stringify(body), JSON.stringify([...response.headers])].join("\n");
      for (const secret of SECRETS) expect(seen).not.toContain(secret);
      return { status: response.status, body, text, log: text ? JSON.parse(text) : null };
    },
  };
}

const CONNECT = "https://api.vercel.com/v1/connect/token/";
const issued = (token: string, changes: Record<string, unknown> = {}): Step => ({
  status: 200,
  body: {
    token,
    tokenId: "stk_test",
    expiresAt: Date.parse(NOW) + HOUR,
    connector: { id: "scl_test", type: "github", uid: "github/screed-worker" },
    ...changes,
  },
});
/** Vercel Connect's error shape; the message repeats every secret, as a careless one might. */
const denied = (status: number, code?: string): Step => ({
  status,
  body: { error: { code, message: `no: ${SECRETS.join(" ")}` } },
});
const refusedByGitHub = (status: number, headers?: Record<string, string>): Step => ({
  status,
  body: { message: `no: ${SECRETS.join(" ")}` },
  headers,
});
const bearer = (call: Call | undefined) => new Headers(call?.init.headers).get("authorization");

const noRuns: Step = { status: 200, body: { workflow_runs: [] } };
const listed = (id: number, title = TITLE): Step => ({
  status: 200,
  body: { workflow_runs: [{ id, display_title: title }] },
});
const created = (id: number): Step => ({ status: 200, body: { workflow_run_id: id } });

describe("who may trigger the worker", () => {
  it.each([undefined, "preview", "development"])(
    "does nothing when VERCEL_ENV is %s",
    async (v) => {
      const gh = github({}, { VERCEL_ENV: v });
      expect((await gh.run()).status).toBe(404);
      expect(gh.calls).toHaveLength(0);
    },
  );

  it.each([
    ["no event type", { "ce-type": null }],
    ["another event type", { "ce-type": "com.example" }],
    ["no execution ID", { "ce-id": null }],
    ["an unsafe execution ID", { "ce-id": "a b)" }],
    ["another schedule", { "ce-vssschedulename": "other" }],
    ["a schedule created at runtime", { "ce-vssschedulesource": "dynamic" }],
    ["no scheduled time", { "ce-vssscheduledat": null }],
    ["an invalid scheduled time", { "ce-vssscheduledat": "soon" }],
  ])("refuses a request with %s", async (_name, changes) => {
    const gh = github({});
    expect(parseOccurrence(scheduled(changes))).toBeNull();
    expect((await gh.run(scheduled(changes))).status).toBe(400);
    expect(gh.calls).toHaveLength(0);
  });

  it.each([undefined, "", "false", "TRUE", "1"])("stays off when the switch is %s", async (v) => {
    const gh = github({}, { SCREED_WORKER_TRIGGER_ENABLED: v });
    const { status, body } = await gh.run();
    expect([status, body.outcome]).toEqual([503, "disabled"]);
    expect(gh.calls).toHaveLength(0);
  });

  it.each([
    ["missing", undefined],
    ["a token instead of a name", TOKEN],
    ["another service", "slack/screed-worker"],
    ["a path", "github/../x/y"],
  ])("fails without any call when the connector is %s", async (_name, value) => {
    const gh = github({}, { SCREED_WORKER_GITHUB_CONNECTOR: value });
    const { status, body } = await gh.run();
    expect([status, body.outcome]).toEqual([500, "not_configured"]);
    expect(gh.calls).toHaveLength(0);
  });
});

describe("GitHub access through Vercel Connect", () => {
  it("asks for this repository and Actions: write only, as the deployment", async () => {
    const gh = github({ dispatches: [created(1)] });
    await gh.run();
    const [request, ...more] = gh.tokenRequests();
    expect(more).toHaveLength(0);
    expect(request!.url).toBe(`${CONNECT}github%2Fscreed-worker`);
    // Exactly what @vercel/connect 3.0.7 sends for the same request.
    expect(request!.init.body).toBe(
      JSON.stringify({
        subject: { type: "app" },
        scopes: ["*"],
        authorizationDetails: [
          {
            type: "github_app_installation",
            repositories: ["Flux-web3/Screed"],
            permissions: ["actions:write"],
          },
        ],
        validityBufferMs: 300_000,
      }),
    );
    expect(bearer(request)).toBe(`Bearer ${IDENTITY}`);
    expect(request!.init.redirect).toBe("error");
    expect(request!.init.signal).toBeInstanceOf(AbortSignal);
  });

  it("sends the identity only to Vercel and the token only to GitHub", async () => {
    const gh = github({ dispatches: [created(1)] });
    await gh.run();
    for (const call of gh.calls) {
      const host = new URL(call.url).host;
      expect(bearer(call)).toBe(`Bearer ${host === "api.vercel.com" ? IDENTITY : TOKEN}`);
      expect(["api.vercel.com", "api.github.com"]).toContain(host);
    }
  });

  it("ignores a GitHub token left in the environment", async () => {
    const env = { SCREED_WORKER_DISPATCH_TOKEN: SECOND_TOKEN, GITHUB_TOKEN: SECOND_TOKEN };
    const gh = github({ dispatches: [created(1)] }, env);
    expect((await gh.run()).body.outcome).toBe("dispatched");
    expect(gh.toGitHub().map(bearer)).toEqual(Array(2).fill(`Bearer ${TOKEN}`));
  });

  it.each([null, "", "not a token"])("asks nobody when the identity is %j", async (value) => {
    const gh = github({});
    const { status, body, log } = await gh.run(scheduled({ "x-vercel-oidc-token": value }));
    expect([status, body.outcome]).toEqual([502, "credential_refused"]);
    expect(log.connect_error).toBe("no_vercel_identity");
    expect(gh.calls).toHaveLength(0);
  });

  it.each([
    ["the connection was revoked", 400, "no_token"],
    ["the app was uninstalled", 403, "connector_installation_required"],
    ["the project or environment is not linked", 403, "forbidden"],
    ["the connector was deleted", 404, "not_found"],
    ["the app lacks the permission", 422, "invalid_permissions"],
    ["the identity is not accepted", 401, "unauthorized"],
  ])("fails at once, before GitHub, when %s", async (_name, code, error) => {
    const gh = github({ tokens: [denied(code, error)] });
    const { status, body, log } = await gh.run();
    expect([status, body]).toEqual([502, { outcome: "credential_refused", run_id: null }]);
    expect([log.connect_status, log.connect_error]).toEqual([code, error]);
    expect(gh.toGitHub()).toHaveLength(0);
    expect(gh.sleeps).toHaveLength(0);
  });

  it.each<[string, Step]>([
    ["a timeout", "timeout"],
    ["a server error", denied(503, "unavailable")],
    ["a rate limit", denied(429, "rate_limited")],
    ["a token that has already expired", issued(SECOND_TOKEN, { expiresAt: Date.parse(NOW) })],
    ["a token without an expiry", issued(SECOND_TOKEN, { expiresAt: undefined })],
  ])("asks Vercel Connect once more after %s", async (_name, first) => {
    const gh = github({ tokens: [first, issued(TOKEN)], dispatches: [created(2)] });
    expect((await gh.run()).body.outcome).toBe("dispatched");
    expect(gh.sleeps).toEqual([10_000]);
    expect(bearer(gh.posts()[0])).toBe(`Bearer ${TOKEN}`);

    const still = github({ tokens: [first, first] });
    const { status, body } = await still.run();
    expect([status, body.outcome]).toEqual([503, "credential_unavailable"]);
    expect(still.toGitHub()).toHaveLength(0);
  });

  it.each<[string, Step]>([
    ["a user's token", issued(`ghu_${"a".repeat(36)}`)],
    ["a personal access token", issued(`github_pat_${"a".repeat(40)}`)],
    ["a token that would break the header", issued(`${TOKEN}\nX-Other: 1`)],
    ["another kind of connector", issued(TOKEN, { connector: { type: "api-key" } })],
    ["no token", { status: 200, body: {} }],
    ["no JSON", { status: 200 }],
  ])("refuses %s", async (_name, step) => {
    const gh = github({ tokens: [step] });
    const { status, log } = await gh.run();
    expect([status, log.outcome]).toEqual([502, "credential_refused"]);
    expect(log.connect_error).toBe("unexpected_token");
    expect(gh.toGitHub()).toHaveLength(0);
  });

  it("logs no error code that could be a secret", async () => {
    for (const code of [TOKEN, undefined, "Has Spaces", 7 as unknown as string]) {
      const { log } = await github({ tokens: [denied(403, code)] }).run();
      expect(log.connect_error).toBe("unknown");
    }
  });
});

describe("a token GitHub no longer accepts", () => {
  const expired = refusedByGitHub(401);

  it("is replaced once and the trigger continues", async () => {
    const tokens = [issued(TOKEN), issued(SECOND_TOKEN)];
    const atLookup = github({ tokens, lists: [expired, noRuns], dispatches: [created(3)] });
    expect((await atLookup.run()).body).toEqual({ outcome: "dispatched", run_id: 3 });
    expect(atLookup.toGitHub().map(bearer)).toEqual(
      [TOKEN, SECOND_TOKEN, SECOND_TOKEN].map((token) => `Bearer ${token}`),
    );
    const atDispatch = github({ tokens, dispatches: [expired, created(4)] });
    expect((await atDispatch.run()).body).toEqual({ outcome: "dispatched", run_id: 4 });
  });

  it("fails when the replacement is refused too", async () => {
    const tokens = [issued(TOKEN), issued(SECOND_TOKEN)];
    const gh = github({ tokens, lists: [expired, expired] });
    const { status, log } = await gh.run();
    expect([status, log.outcome, log.github_status]).toEqual([502, "rejected", 401]);
    expect(gh.posts()).toHaveLength(0);
  });

  it("is never replaced twice in one trigger", async () => {
    const tokens = [issued(TOKEN), issued(SECOND_TOKEN)];
    const gh = github({ tokens, lists: [expired, noRuns], dispatches: [expired] });
    expect((await gh.run()).body.outcome).toBe("rejected");
    expect(gh.tokenRequests()).toHaveLength(2);
  });

  it.each<[string, Step[], number, string]>([
    ["revoked", [denied(400, "no_token")], 502, "credential_refused"],
    ["unavailable", ["timeout", "timeout"], 503, "credential_unavailable"],
  ])("names the connection as the cause when it is %s", async (_name, replies, code, outcome) => {
    for (const script of [{ lists: [expired] }, { dispatches: [expired] }]) {
      const { status, log } = await github({
        tokens: [issued(TOKEN), ...replies],
        ...script,
      }).run();
      expect([status, log.outcome, log.github_status]).toEqual([code, outcome, 401]);
    }
  });
});

describe("dispatch", () => {
  it("starts worker.yml on main and reports the run GitHub created", async () => {
    const gh = github({ dispatches: [created(4711)] });
    const { status, body } = await gh.run();
    expect([status, body]).toEqual([200, { outcome: "dispatched", run_id: 4711 }]);
    const [post] = gh.posts();
    expect(post!.url).toBe(
      "https://api.github.com/repos/Flux-web3/Screed/actions/workflows/worker.yml/dispatches",
    );
    expect(JSON.parse(String(post!.init.body))).toEqual({
      ref: "main",
      inputs: {
        execution_id: ID,
        scheduled_at: "2026-12-23T08:00:00.000Z",
        received_at: NOW,
      },
      return_run_details: true,
    });
    expect(bearer(post)).toBe(`Bearer ${TOKEN}`);
    expect(post!.init.redirect).toBe("error");
    expect(post!.init.signal).toBeInstanceOf(AbortSignal);
  });

  it("logs origin, times and run", async () => {
    const ok = await github({ dispatches: [created(4711)] }).run();
    expect(JSON.parse(ok.text)).toEqual({
      event: "worker_trigger",
      origin: "vercel_schedule",
      outcome: "dispatched",
      execution_id: ID,
      scheduled_at: "2026-12-23T08:00:00.000Z",
      received_at: NOW,
      delay_seconds: 432,
      attempts: 1,
      github_status: 200,
      connect_status: null,
      connect_error: null,
      github_run_id: 4711,
      github_run_url: "https://github.com/Flux-web3/Screed/actions/runs/4711",
    });
  });

  it("drops an occurrence delivered after the next one is due", async () => {
    const gh = github({});
    const { status, body } = await gh.run(
      scheduled({ "ce-vssscheduledat": "2026-12-23T06:00:00.000Z" }),
    );
    expect([status, body.outcome]).toEqual([503, "stale"]);
    expect(gh.calls).toHaveLength(0);
  });

  it("still dispatches an occurrence that is merely late", async () => {
    const gh = github({ dispatches: [created(5)] });
    const { body } = await gh.run(scheduled({ "ce-vssscheduledat": "2026-12-23T06:10:00.000Z" }));
    expect(body.outcome).toBe("dispatched");
  });
});

describe("duplicate deliveries", () => {
  it("does not dispatch an execution that already has a run", async () => {
    const gh = github({ lists: [listed(99)] });
    const { status, body } = await gh.run();
    expect([status, body]).toEqual([200, { outcome: "already_dispatched", run_id: 99 }]);
    expect(gh.posts()).toHaveLength(0);
  });

  it("does not confuse another execution, or a longer ID, with this one", async () => {
    const other = listed(98, `Scheduled worker (Vercel schedule ${ID}7)`);
    const gh = github({ lists: [other], dispatches: [created(100)] });
    expect((await gh.run()).body).toEqual({ outcome: "dispatched", run_id: 100 });
  });

  it("recognises a repeat delivery that arrives after the first one dispatched", async () => {
    const first = github({ dispatches: [created(55)] });
    expect((await first.run()).body).toEqual({ outcome: "dispatched", run_id: 55 });
    const repeat = github({ lists: [listed(55)] });
    expect((await repeat.run()).body).toEqual({ outcome: "already_dispatched", run_id: 55 });
    expect(repeat.posts()).toHaveLength(0);
  });

  it("dispatches when the check for duplicates is unavailable", async () => {
    const gh = github({ lists: ["timeout"], dispatches: [created(6)] });
    expect((await gh.run()).body.outcome).toBe("dispatched");
  });
});

describe("failures", () => {
  it.each([
    ["insufficient permissions", 403],
    ["a repository the app cannot see", 404],
    ["a disabled workflow", 422],
  ])("reports %s once, without retrying", async (_name, code) => {
    // Without the permission, GitHub refuses the lookup in the same way.
    const no = refusedByGitHub(code);
    const gh = github({ lists: [no], dispatches: [no] });
    const { status, body, text } = await gh.run();
    expect([status, body]).toEqual([502, { outcome: "rejected", run_id: null }]);
    expect(JSON.parse(text).github_status).toBe(code);
    expect(gh.posts()).toHaveLength(1);
  });

  it.each<[string, Step]>([
    ["429", refusedByGitHub(429)],
    ["403 with Retry-After", refusedByGitHub(403, { "retry-after": "60" })],
    ["403 with no requests left", refusedByGitHub(403, { "x-ratelimit-remaining": "0" })],
  ])("stops at a rate limit (%s)", async (_name, limited) => {
    const atLookup = github({ lists: [limited] });
    const { status, body } = await atLookup.run();
    expect([status, body]).toEqual([503, { outcome: "rate_limited", run_id: null }]);
    expect(atLookup.posts()).toHaveLength(0);
    const atDispatch = github({ dispatches: [limited] });
    expect((await atDispatch.run()).body.outcome).toBe("rate_limited");
    expect(atDispatch.posts()).toHaveLength(1);
  });

  it("finds the run of a dispatch that timed out instead of dispatching twice", async () => {
    const gh = github({ lists: [noRuns, noRuns, listed(77)], dispatches: ["timeout"] });
    expect((await gh.run()).body).toEqual({ outcome: "dispatched", run_id: 77 });
    expect(gh.posts()).toHaveLength(1);
  });

  it.each<[string, Step]>([
    ["a timeout", "timeout"],
    ["a server error", { status: 503 }],
  ])("asks once more after %s that created nothing", async (_name, first) => {
    const gh = github({ dispatches: [first, created(78)] });
    expect((await gh.run()).body).toEqual({ outcome: "dispatched", run_id: 78 });
    expect(gh.posts()).toHaveLength(2);
  });

  it("gives up after two attempts and reports failure", async () => {
    const gh = github({ dispatches: [{ status: 502 }, "timeout"] });
    const { status, body, text } = await gh.run();
    expect([status, body]).toEqual([504, { outcome: "unconfirmed", run_id: null }]);
    expect(JSON.parse(text).attempts).toBe(2);
    expect(gh.posts()).toHaveLength(2);
  });

  it.each<[string, Step]>([
    ["204 without a run", { status: 204 }],
    ["200 without a run", { status: 200, body: {} }],
    ["200 with an unusable run ID", { status: 200, body: { workflow_run_id: "7" } }],
  ])("does not call %s a success, nor dispatch again", async (_name, step) => {
    const gh = github({ dispatches: [step] });
    expect((await gh.run()).body.outcome).toBe("unconfirmed");
    expect(gh.posts()).toHaveLength(1);
    const confirmed = github({ lists: [noRuns, listed(80)], dispatches: [step] });
    expect((await confirmed.run()).body).toEqual({ outcome: "dispatched", run_id: 80 });
  });
});

describe("schedule configuration", () => {
  const file = (path: string) => fileURLToPath(new URL(`../../${path}`, import.meta.url));
  const config = JSON.parse(readFileSync(file("vercel.json"), "utf8"));
  const workflow = readFileSync(file("../../.github/workflows/worker.yml"), "utf8");
  const route = "src/app/internal/dispatch-worker/route.ts";

  it("declares one two-hourly Vercel Schedule and no legacy cron job", () => {
    // No `jitter`: Hobby fixes it at 15 minutes.
    expect(config.schedules).toEqual({
      "production-worker": {
        schedule: "10 */2 * * *",
        timezone: "UTC",
        function: "internal/dispatch-worker",
      },
    });
    expect(config.crons).toBeUndefined();
  });

  it("keeps every start away from minute 00, as Jobicy asks", () => {
    const minute = Number(config.schedules["production-worker"].schedule.split(" ")[0]);
    expect(minute).toBeGreaterThanOrEqual(5);
    expect(minute + 15).toBeLessThanOrEqual(55); // Hobby starts it up to 15 minutes later
  });

  it("targets a function only the scheduler can invoke", () => {
    expect(existsSync(file(route))).toBe(true);
    expect(route).toBe(`src/app/${config.schedules["production-worker"].function}/route.ts`);
    expect(config.functions[route].experimentalTriggers).toEqual([{ type: "schedule/v1beta" }]);
    // Longer than every timeout and pause of one trigger together (121 s).
    expect(config.functions[route].maxDuration).toBeGreaterThanOrEqual(150);
  });

  it("matches the workflow's inputs and run name", () => {
    expect(workflow).toContain(`format('${TITLE.replace(ID, "{0}")}', inputs.execution_id)`);
    for (const input of ["execution_id", "scheduled_at", "received_at"]) {
      expect(workflow).toContain(`      ${input}:\n`);
    }
  });
});
