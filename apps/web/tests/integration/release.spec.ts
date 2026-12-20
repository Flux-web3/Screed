/**
 * Release acceptance (Batch 10): the release tooling and the ingestion, dedupe
 * and monitoring paths, run against the real web build, the real API and a
 * disposable PostgreSQL database seeded with synthetic fixture data only.
 * The user journey itself is covered by app.spec.ts and admin.spec.ts; the
 * traceability matrix is in docs/PRODUCTION_LAUNCH.md.
 */
import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

import { API_PORT, INTEGRATION_API_ENV } from "../../playwright.integration.config";

const API = `http://127.0.0.1:${API_PORT}`;
const WEB = "http://localhost:3200";
const PYTHON = process.env.SCREED_PYTHON ?? "python";

type Run = { code: number; stdout: string; stderr: string };

function python(args: string[], env: Record<string, string> = {}): Run {
  try {
    const stdout = execFileSync(PYTHON, args, {
      cwd: "../api",
      env: { ...process.env, ...INTEGRATION_API_ENV, ...env },
      encoding: "utf8",
      timeout: 180_000,
      stdio: ["ignore", "pipe", "pipe"],
    });
    return { code: 0, stdout, stderr: "" };
  } catch (caught) {
    const error = caught as { status: number; stdout: string; stderr: string };
    return { code: error.status, stdout: error.stdout ?? "", stderr: error.stderr ?? "" };
  }
}

test("post-deploy verification passes against the real web and API", () => {
  const run = python([
    "-m",
    "screed_api.release",
    "verify",
    "--api",
    API,
    "--web",
    WEB,
    "--allow-http", // local servers; production requires https (and HSTS)
    "--expect-admin-ui", // the integration build enables the operator console
    "--wait",
    "30",
  ]);
  const report = JSON.parse(run.stdout) as {
    ok: boolean;
    checks: { check: string; ok: boolean }[];
  };
  expect(report.checks.filter((c) => !c.ok)).toEqual([]);
  expect(report.ok).toBe(true);
  expect(run.code).toBe(0);
});

test("the release gates accept the migrated database and the production guard runs", () => {
  const preflight = python(["-m", "screed_api.release", "preflight"]);
  expect(preflight.code).toBe(0);
  expect(JSON.parse(preflight.stdout).state).toBe("ok");
  // The integration API runs with ENVIRONMENT=test: a production release check must refuse it.
  const config = python(["-m", "screed_api.release", "check-config"]);
  expect(config.code).toBe(1);
});

test("re-ingestion is idempotent; duplicates merge only on the same URL and company", async ({
  request,
}) => {
  type Detail = {
    id: string;
    company: { name: string } | null;
    listings: { original_url: string }[];
  };
  const jobsFor = async (q: string): Promise<Detail[]> => {
    const response = await request.get(`${API}/v1/jobs`, { params: { q, limit: "50" } });
    expect(response.status()).toBe(200);
    const items = ((await response.json()) as { items: { id: string }[] }).items;
    return Promise.all(
      items.map(async (job) => (await request.get(`${API}/v1/jobs/${job.id}`)).json()),
    );
  };
  const listingUrls = (jobs: Detail[], url: string) =>
    jobs.filter((job) => job.listings.some((l) => l.original_url.startsWith(url)));

  const before = (await jobsFor("Engineer")).map((job) => job.id).sort();
  for (const source of ["fixture_board_a", "fixture_board_b"]) {
    const run = python(["-m", "screed_api.ingestion.cli", "run", source]);
    expect(run.code, run.stderr).toBe(0);
  }
  const engineers = await jobsFor("Engineer");
  expect(engineers.map((job) => job.id).sort()).toEqual(before); // nothing new on a re-run

  // Same job-specific URL and same company on two sources: one job, two listings.
  const merged = listingUrls(engineers, "https://careers.fixture-analytics.example/jobs/1001");
  expect(merged).toHaveLength(1);
  expect(merged[0]!.listings).toHaveLength(2);

  // Same URL, different company: never merged.
  const sameUrl = listingUrls(engineers, "https://placeholder-fintech.example/jobs/1007");
  expect(sameUrl).toHaveLength(2);
  expect(sameUrl.every((job) => job.listings.length === 1)).toBe(true);

  // Same title and company, different URL: never merged.
  const analysts = (await jobsFor("Data Analyst")).filter((job) =>
    job.company?.name.toLowerCase().startsWith("fixture analytics"),
  );
  expect(analysts.length).toBeGreaterThanOrEqual(2);
  expect(analysts.every((job) => job.listings.length === 1)).toBe(true);
});

test("monitoring reports a missing worker without exposing the admin token", () => {
  const token = INTEGRATION_API_ENV.ADMIN_API_TOKEN;
  // No long-running worker exists in this environment: monitoring must say so.
  const run = python(["-m", "screed_api.release", "monitor", "--api", API, "--wait", "10"], {
    SCREED_ADMIN_TOKEN: token,
  });
  const summary = JSON.parse(run.stdout) as { status: string; reasons: string[] };
  expect(run.code).toBe(1);
  expect(summary.status).toBe("failing");
  expect(summary.reasons).toContain("worker_not_running");
  expect(run.stdout + run.stderr).not.toContain(token);

  const unauthenticated = python(["-m", "screed_api.release", "monitor", "--api", API], {
    SCREED_ADMIN_TOKEN: "",
  });
  expect(unauthenticated.code).toBe(1);
  expect(JSON.parse(unauthenticated.stdout).reasons).toEqual(["admin_token_missing"]);
});

test("a worker pass after a restart runs what is due, then finds nothing", () => {
  const first = python(["-m", "screed_api.worker.cli", "once"]);
  expect(first.code, first.stderr).toBe(0);
  const second = python(["-m", "screed_api.worker.cli", "once"]);
  expect(second.code, second.stderr).toBe(0);
  expect(JSON.parse(second.stdout).ran).toEqual([]);
});
