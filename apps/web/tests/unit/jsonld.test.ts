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

  it("states the original date of an advert that is recruiting again", () => {
    const again = F.detail(F.AGAIN) as JobDetail;
    expect(again.recruiting_since).toBe("2026-12-15T08:00:00Z");
    expect(jobPostingJsonLd(again, URL)!.datePosted).toBe("2026-10-01T08:00:00Z");
    // A round does not give a date to an advert that has none.
    expect(jobPostingJsonLd({ ...again, published_at: null }, URL)).toBeNull();
  });

  it("is never produced for synthetic, closed or incomplete listings", () => {
    expect(jobPostingJsonLd({ ...genuine, is_synthetic: true }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, status: "closed" }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, published_at: null }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, company: null }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, description: null }, URL)).toBeNull();
  });

  it("respects source terms that forbid structured data", () => {
    const listing = genuine.listings[0]!;
    const restricted = { ...listing, source_key: "jobicy", structured_data_allowed: false };
    expect(jobPostingJsonLd({ ...genuine, listings: [restricted] }, URL)).toBeNull();
    expect(jobPostingJsonLd({ ...genuine, listings: [listing, restricted] }, URL)).toBeNull();
    // A restricted listing that has left its source no longer blocks the job.
    const gone = { ...restricted, missing_since: "2026-12-18T00:00:00Z" };
    expect(jobPostingJsonLd({ ...genuine, listings: [listing, gone] }, URL)).not.toBeNull();
    expect(jobPostingJsonLd({ ...genuine, listings: [] }, URL)).toBeNull();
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
