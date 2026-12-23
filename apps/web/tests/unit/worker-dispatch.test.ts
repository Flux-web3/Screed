import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { handleScheduledDispatch, parseOccurrence, type Dependencies } from "@/lib/worker-dispatch";

const ID = "schx_def456";
const TITLE = `Scheduled worker (Vercel schedule ${ID})`;
// Shaped like a fine-grained token, assembled here so no scanner mistakes it for one.
const TOKEN = ["github", "pat", "TESTONLY".repeat(4)].join("_");
const NOW = "2026-12-23T08:07:12.000Z";

const scheduled = (changes: Record<string, string | null> = {}) => {
  const headers = new Headers({
    "ce-type": "com.vercel.schedule.v1beta",
    "ce-id": ID,
    "ce-vssschedulename": "production-worker",
    "ce-vssschedulesource": "static",
    "ce-vssscheduledat": "2026-12-23T08:00:00.000Z",
  });
  for (const [name, value] of Object.entries(changes)) {
    if (value === null) headers.delete(name);
    else headers.set(name, value);
  }
  return headers;
};

type Step = { status: number; body?: unknown } | "timeout";
type Call = { method: string; url: string; init: RequestInit };

/** GitHub as a script: answers for each listing of runs and each dispatch, in order. */
function github(script: { lists?: Step[]; dispatches?: Step[] }, env: Dependencies["env"] = {}) {
  const calls: Call[] = [];
  const lines: string[] = [];
  const sleeps: number[] = [];
  const lists = [...(script.lists ?? [])];
  const dispatches = [...(script.dispatches ?? [])];
  const overrides: Partial<Dependencies> = {
    env: {
      VERCEL_ENV: "production",
      SCREED_WORKER_TRIGGER_ENABLED: "true",
      SCREED_WORKER_DISPATCH_TOKEN: TOKEN,
      ...env,
    },
    now: () => new Date(NOW),
    sleep: async (ms) => void sleeps.push(ms),
    log: (line) => void lines.push(line),
    fetch: async (input, init = {}) => {
      const method = init.method ?? "GET";
      calls.push({ method, url: String(input), init });
      const step = method === "POST" ? dispatches.shift() : (lists.shift() ?? noRuns);
      if (step === undefined) throw new Error("unexpected dispatch");
      if (step === "timeout") throw new DOMException(`timed out ${TOKEN}`, "TimeoutError");
      const body = step.body === undefined ? null : JSON.stringify(step.body);
      return new Response(body, { status: step.status });
    },
  };
  return {
    calls,
    lines,
    sleeps,
    posts: () => calls.filter((call) => call.method === "POST"),
    run: async (headers = scheduled()) => {
      const response = await handleScheduledDispatch(headers, overrides);
      return { status: response.status, body: await response.json(), text: lines.join("\n") };
    },
  };
}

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
    ["a classic, account-wide token", `ghp_${"a".repeat(36)}`],
    ["malformed", `${TOKEN}\nX-Other: 1`],
  ])("fails without calling GitHub when the token is %s", async (_name, value) => {
    const gh = github({}, { SCREED_WORKER_DISPATCH_TOKEN: value });
    const { status, body } = await gh.run();
    expect([status, body.outcome]).toEqual([500, "not_configured"]);
    expect(gh.calls).toHaveLength(0);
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
    expect(new Headers(post!.init.headers).get("authorization")).toBe(`Bearer ${TOKEN}`);
    expect(post!.init.redirect).toBe("error");
    expect(post!.init.signal).toBeInstanceOf(AbortSignal);
  });

  it("logs origin, times and run, and never the token", async () => {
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
      github_run_id: 4711,
      github_run_url: "https://github.com/Flux-web3/Screed/actions/runs/4711",
    });
    const refused: Step = { status: 401, body: { message: `bad ${TOKEN}` } };
    for (const script of [
      { dispatches: [created(1)] },
      { lists: [refused] },
      { dispatches: [refused] },
      { lists: Array<Step>(9).fill("timeout"), dispatches: Array<Step>(2).fill("timeout") },
    ]) {
      const { text, body } = await github(script).run();
      expect(text + JSON.stringify(body)).not.toContain("github_pat");
    }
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

  it("dispatches when the check for duplicates is unavailable", async () => {
    const gh = github({ lists: ["timeout"], dispatches: [created(6)] });
    expect((await gh.run()).body.outcome).toBe("dispatched");
  });
});

describe("failures", () => {
  it.each([401, 403, 404, 422, 429])("reports GitHub's %i once, without retrying", async (code) => {
    const gh = github({ dispatches: [{ status: code, body: { message: "no" } }] });
    const { status, body, text } = await gh.run();
    expect([status, body]).toEqual([502, { outcome: "rejected", run_id: null }]);
    expect(JSON.parse(text).github_status).toBe(code);
    expect(gh.posts()).toHaveLength(1);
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
    // Longer than every timeout and pause of the dispatcher together (59 s).
    expect(config.functions[route].maxDuration).toBeGreaterThanOrEqual(90);
  });

  it("matches the workflow's inputs and run name", () => {
    expect(workflow).toContain(`format('${TITLE.replace(ID, "{0}")}', inputs.execution_id)`);
    for (const input of ["execution_id", "scheduled_at", "received_at"]) {
      expect(workflow).toContain(`      ${input}:\n`);
    }
  });
});
