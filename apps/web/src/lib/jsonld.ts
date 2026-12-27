/**
 * schema.org JobPosting for genuine listings only.
 *
 * Emitted only when the job is not synthetic, is open and still offered, has a description, a
 * source publication date, a hiring organization and a location or remote
 * arrangement — the facts Google requires. Every value comes from the API;
 * nothing is inferred, and optional properties are omitted when unknown.
 *
 * Provider terms come first: some job sources forbid passing their listings to
 * search engines as structured data. JSON-LD is emitted only when every listing
 * still present for the job comes from a source whose reviewed terms allow it
 * (`structured_data_allowed`, set by the API from the source policy).
 */
import type { JobDetail } from "./api/types";

const EMPLOYMENT_TYPES: Record<string, string> = {
  full_time: "FULL_TIME",
  part_time: "PART_TIME",
  contract: "CONTRACTOR",
  temporary: "TEMPORARY",
  internship: "INTERN",
};

const UNITS: Record<string, string> = {
  year: "YEAR",
  month: "MONTH",
  week: "WEEK",
  day: "DAY",
  hour: "HOUR",
};

export function jobPostingJsonLd(job: JobDetail, pageUrl: string): Record<string, unknown> | null {
  if (job.is_synthetic || job.status !== "open" || job.availability !== "active") return null;
  if (!job.description || !job.published_at || !job.company) return null;
  const present = job.listings.filter((listing) => !listing.missing_since);
  if (!present.length || !present.every((listing) => listing.structured_data_allowed)) return null;
  const remote = job.work_mode === "remote";
  const hasPlace = Boolean(job.country_code || job.city || job.location_text);
  if (!remote && !hasPlace) return null;

  const posting: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    title: job.title,
    description: job.description,
    datePosted: job.recruiting_since ?? job.published_at,
    hiringOrganization: { "@type": "Organization", name: job.company.name },
    identifier: { "@type": "PropertyValue", name: "SCREED", value: job.id },
    url: pageUrl,
  };
  if (job.closes_at) posting.validThrough = job.closes_at;
  const employment = job.employment_type ? EMPLOYMENT_TYPES[job.employment_type] : undefined;
  if (employment) posting.employmentType = employment;
  if (hasPlace) {
    const address: Record<string, string> = { "@type": "PostalAddress" };
    if (job.city) address.addressLocality = job.city;
    if (job.country_code) address.addressCountry = job.country_code;
    if (!job.city && !job.country_code && job.location_text)
      address.addressLocality = job.location_text;
    posting.jobLocation = { "@type": "Place", address };
  }
  if (remote) {
    posting.jobLocationType = "TELECOMMUTE";
    if (job.country_code) {
      posting.applicantLocationRequirements = { "@type": "Country", name: job.country_code };
    }
  }
  const salary = job.salary;
  const unit = salary?.period ? UNITS[salary.period] : undefined;
  if (salary?.currency && unit && (salary.min != null || salary.max != null)) {
    const value: Record<string, unknown> = { "@type": "QuantitativeValue", unitText: unit };
    if (salary.min != null) value.minValue = Number(salary.min);
    if (salary.max != null) value.maxValue = Number(salary.max);
    posting.baseSalary = { "@type": "MonetaryAmount", currency: salary.currency, value };
  }
  if (job.skills.length) posting.skills = job.skills.join(", ");
  return posting;
}

/** Serialize for a <script type="application/ld+json"> without breaking out of it. */
export function jsonLdScript(data: Record<string, unknown>): string {
  return JSON.stringify(data)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026");
}
