import { describe, expect, it } from "vitest";

import * as F from "../mock-api/fixtures.mjs";
import { STATUSES as APPLICATION_STATUSES } from "@/lib/applications";
import { REMOTE_AREAS } from "@/lib/places";
import { payloadFromForm, emptyForm } from "@/lib/preferences";
import {
  EMPLOYMENT_TYPES,
  JOB_FUNCTIONS,
  SENIORITIES,
  SORTS,
  SUPPORT,
  WORK_MODES,
} from "@/lib/search";

import { enumOf, openapi, schemaErrors } from "./openapi";

describe("frontend constants match the API contract", () => {
  it.each([
    ["work_mode", WORK_MODES],
    ["seniority", SENIORITIES],
    ["employment_type", EMPLOYMENT_TYPES],
    ["job_function", JOB_FUNCTIONS],
    ["support", SUPPORT],
    ["sort", SORTS],
  ])("job search %s values", (param, values) => {
    expect([...values]).toEqual(enumOf("/v1/jobs", "get", param));
  });

  it("application statuses match the API", () => {
    expect([...APPLICATION_STATUSES]).toEqual(enumOf("/v1/me/applications", "get", "status"));
  });

  it("every endpoint the web app calls exists with that method", () => {
    const calls: [string, string][] = [
      ["/v1/jobs", "get"],
      ["/v1/jobs/{job_id}", "get"],
      ["/v1/jobs/{job_id}/clicks", "post"],
      ["/v1/owner/dashboard", "get"],
      ["/v1/support", "get"],
      ["/v1/owner/contacts", "get"],
      ["/v1/owner/contacts", "post"],
      ["/v1/owner/contacts/order", "put"],
      ["/v1/owner/contacts/{contact_id}", "put"],
      ["/v1/owner/contacts/{contact_id}", "delete"],
      ["/v1/companies/{company_id}", "get"],
      ["/v1/auth/login", "post"],
      ["/v1/auth/register", "post"],
      ["/v1/auth/logout", "post"],
      ["/v1/auth/telegram/miniapp", "post"],
      ["/v1/auth/password-reset/request", "post"],
      ["/v1/auth/password-reset/confirm", "post"],
      ["/v1/me/applications", "get"],
      ["/v1/me/applications", "post"],
      ["/v1/me/applications/overview", "get"],
      ["/v1/me/applications/analytics", "get"],
      ["/v1/me/applications/calendar", "get"],
      ["/v1/me/applications/interviews", "get"],
      ["/v1/me/applications/by-job", "get"],
      ["/v1/me/applications/{application_id}", "get"],
      ["/v1/me/applications/{application_id}", "patch"],
      ["/v1/me/applications/{application_id}", "delete"],
      ["/v1/me/applications/{application_id}/interviews", "post"],
      ["/v1/me/applications/{application_id}/interviews/{interview_id}", "patch"],
      ["/v1/me/applications/{application_id}/reminders", "post"],
      ["/v1/me/applications/{application_id}/reminders/{reminder_id}", "delete"],
      ["/v1/auth/email-verification/request", "post"],
      ["/v1/auth/email-verification/confirm", "post"],
      ["/v1/me", "get"],
      ["/v1/me", "delete"],
      ["/v1/me/profile", "patch"],
      ["/v1/me/export", "get"],
      ["/v1/me/preferences", "post"],
      ["/v1/me/preferences/{profile_id}", "put"],
      ["/v1/me/preferences/{profile_id}", "delete"],
      ["/v1/me/preferences/{profile_id}/activate", "post"],
      ["/v1/me/preferences/{profile_id}/deactivate", "post"],
      ["/v1/me/preferences/{profile_id}/default", "post"],
      ["/v1/me/preferences/{profile_id}/recalculate", "post"],
      ["/v1/me/recommendations", "get"],
      ["/v1/me/recommendations/new", "get"],
      ["/v1/me/matches/visit", "post"],
      ["/v1/me/matches/{job_id}", "get"],
      ["/v1/me/viewed-jobs", "get"],
      ["/v1/me/viewed-jobs", "delete"],
      ["/v1/me/viewed-jobs/{job_id}", "put"],
      ["/v1/me/viewed-jobs/{job_id}", "delete"],
      ["/v1/me/not-interested-jobs", "get"],
      ["/v1/me/not-interested-jobs", "delete"],
      ["/v1/me/not-interested-jobs/{job_id}", "get"],
      ["/v1/me/not-interested-jobs/{job_id}", "put"],
      ["/v1/me/not-interested-jobs/{job_id}", "delete"],
      ["/v1/me/hidden-jobs", "get"],
      ["/v1/me/hidden-jobs", "delete"],
      ["/v1/me/hidden-jobs/{job_id}", "get"],
      ["/v1/me/hidden-jobs/{job_id}", "put"],
      ["/v1/me/hidden-jobs/{job_id}", "delete"],
      ["/v1/me/saved-jobs", "get"],
      ["/v1/me/saved-jobs/{job_id}", "put"],
      ["/v1/me/saved-jobs/{job_id}", "delete"],
      ["/v1/me/notifications", "get"],
      ["/v1/me/notifications/settings", "patch"],
      ["/v1/me/notifications/pause", "post"],
      ["/v1/me/notifications/resume", "post"],
      ["/v1/me/telegram", "get"],
      ["/v1/me/telegram", "delete"],
      ["/v1/me/telegram/link", "post"],
    ];
    for (const [path, method] of calls) {
      expect(openapi.paths[path]?.[method], `${method.toUpperCase()} ${path}`).toBeDefined();
    }
  });

  it("Mini App sign-in accepts only the raw init_data string", () => {
    const schema = openapi.components.schemas.MiniAppLoginRequest;
    expect(Object.keys(schema.properties)).toEqual(["init_data"]);
    expect(schema.additionalProperties).toBe(false);
  });

  it("the profile form offers exactly the areas the API knows", () => {
    expect(REMOTE_AREAS).toEqual(
      openapi.components.schemas.Criteria.properties.remote_areas.items.enum,
    );
  });

  it("preference payloads built by the form satisfy PreferenceCreate", () => {
    const form = {
      ...emptyForm(),
      name: "Backend",
      titles: "Backend Engineer, Platform Engineer",
      job_functions: ["engineering"],
      work_modes: ["remote"],
      countries: "ng, Ghana",
      remote_areas: ["worldwide", "apac"],
      salary_minimum: "500000",
      salary_currency: "ngn",
      alert_min_score: "70",
    };
    expect(schemaErrors("PreferenceCreate", payloadFromForm(form))).toEqual([]);
    expect(schemaErrors("PreferenceCreate", payloadFromForm(emptyForm()))).toEqual([]);
  });
});

describe("mock API fixtures conform to the OpenAPI schemas", () => {
  const job = F.JOBS[0];
  it.each([
    ["JobSummary", F.JOBS],
    ["JobDetail", F.JOBS.slice(0, 4).map(F.detail)],
    ["CompanySummary", F.COMPANIES],
    ["AccountOut", [F.account("ada@example.com")]],
    ["ProfileOut", [F.profile()]],
    ["PreferenceOut", [F.preference("00000000-0000-4000-d000-000000000001", { name: "x" })]],
    ["MatchPlaces", [F.places(F.preference("p", {}), () => 1)]],
    ["MatchSummary", [F.recommendation(job, 88)]],
    ["MatchDetail", [F.matchDetail(job, "00000000-0000-4000-d000-000000000001")]],
    ["AlertSettingsOut", [F.alertSettings()]],
    ["NotificationOut", [F.notification(1), F.notification(2, "job_updated", ["salary"])]],
    ["TelegramStatus", [F.telegramStatus(true), F.telegramStatus(false)]],
  ])("%s", (name, values) => {
    for (const value of values as unknown[]) expect(schemaErrors(name, value)).toEqual([]);
  });
});
