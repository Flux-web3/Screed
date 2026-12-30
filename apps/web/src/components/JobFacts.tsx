import type { JobSummary } from "@/lib/api/types";
import {
  EMPLOYMENT_TYPE_LABELS,
  SENIORITY_LABELS,
  WORK_MODE_LABELS,
  formatDate,
  label,
  locationText,
  salaryText,
} from "@/lib/format";

/** Only facts the API returned; unknown values are omitted, not guessed. */
export function JobFacts({ job }: { job: JobSummary }) {
  const facts: { name: string; value: string }[] = [];
  const place = locationText(job);
  if (place) facts.push({ name: "Location", value: place });
  const mode = label(WORK_MODE_LABELS, job.work_mode);
  if (mode) facts.push({ name: "Work arrangement", value: mode });
  if (job.remote_eligibility && job.remote_eligibility.scope !== "unspecified")
    facts.push({ name: "Who can apply", value: job.remote_eligibility.summary });
  const type = label(EMPLOYMENT_TYPE_LABELS, job.employment_type);
  if (type) facts.push({ name: "Employment type", value: type });
  const seniority = label(SENIORITY_LABELS, job.seniority);
  if (seniority) facts.push({ name: "Seniority", value: seniority });
  const salary = salaryText(job.salary);
  if (salary) facts.push({ name: "Salary", value: salary });
  if (job.visa_sponsorship === "offered") facts.push({ name: "Offers", value: "Visa sponsorship" });
  else if (job.visa_sponsorship === "not_offered")
    facts.push({ name: "Offers", value: "No visa sponsorship" });
  if (job.relocation_support === "offered")
    facts.push({ name: "Also offers", value: "Relocation help" });
  const closes = formatDate(job.closes_at);
  if (closes) facts.push({ name: "Closes", value: closes });
  if (!facts.length) return null;
  return (
    <ul className="facts">
      {facts.map((fact) => (
        <li key={fact.name} data-fact={fact.name}>
          <span className="visually-hidden">{fact.name}: </span>
          {fact.name === "Closes" ? `Closes ${fact.value}` : fact.value}
        </li>
      ))}
    </ul>
  );
}
