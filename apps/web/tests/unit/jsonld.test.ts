import { describe, expect, it } from "vitest";

import * as F from "../mock-api/fixtures.mjs";
import type { JobDetail } from "@/lib/api/types";
import { jobPostingJsonLd, jsonLdScript } from "@/lib/jsonld";

const genuine = F.detail(F.JOBS[0]) as JobDetail;
const URL = "https://screed.example/jobs/x";

describe("JobPosting JSON-LD", () => {
  it("uses only facts the API returned", () => {
    const data = jobPostingJsonLd(genuine, URL)!;
    expect(data).toMatchObject({
      "@type": "JobPosting",
      title: "Senior Backend Engineer",
      datePosted: "2026-12-17T08:00:00Z",
      validThrough: "2027-01-31T23:59:00Z",
      employmentType: "FULL_TIME",
      hiringOrganization: { name: "Example Payments Ltd" },
      jobLocation: { address: { addressLocality: "Lagos", addressCountry: "NG" } },
      baseSalary: {
        currency: "NGN",
        value: { minValue: 1200000, maxValue: 1800000, unitText: "MONTH" },
      },
    });
    expect(data).not.toHaveProperty("jobLocationType");
  });

  it("is never produced for synthetic, closed or incomplete listings", () => {
    expect(jobPostingJsonLd({ ...genuine, is_synthetic: true }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, status: "closed" }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, published_at: null }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, company: null }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, description: null }, URL)).toBeNull();
    expect(
      jobPostingJsonLd(
        { ...genuine, work_mode: "on_site", country_code: null, city: null, location_text: null },
        URL,
      ),
    ).toBeNull();
  });

  it("omits unknown optional facts instead of inventing them", () => {
    const data = jobPostingJsonLd(
      { ...genuine, salary: null, closes_at: null, employment_type: null },
      URL,
    )!;
    expect(data).not.toHaveProperty("baseSalary");
    expect(data).not.toHaveProperty("validThrough");
    expect(data).not.toHaveProperty("employmentType");
  });

  it("marks remote jobs as telecommute", () => {
    const data = jobPostingJsonLd(
      { ...genuine, work_mode: "remote", city: null, location_text: null },
      URL,
    )!;
    expect(data.jobLocationType).toBe("TELECOMMUTE");
    expect(data.applicantLocationRequirements).toEqual({ "@type": "Country", name: "NG" });
  });

  it("cannot break out of the script element", () => {
    const script = jsonLdScript({ title: "</script><script>alert(1)</script>" });
    expect(script).not.toContain("</script>");
  });
});
