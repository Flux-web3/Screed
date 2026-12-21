/** Candidate profile: shared labels, field configuration and insight types. */

export type EvidenceStatus = "confirmed" | "unconfirmed" | "missing";

export type FitSkill = {
  skill: string;
  status: EvidenceStatus;
  evidence: { kind: string; id: string; label: string; linked_by: string }[];
};

export type FitRequirement = {
  text: string;
  kind: "skills" | "years" | "education" | "other";
  status: EvidenceStatus | "partial" | "undetermined";
  skills: string[];
  detail: string | null;
};

export type CareerFit = {
  job_id: string;
  job_title: string;
  skills: FitSkill[];
  requirements: FitRequirement[];
  related_experience: { id: string; title: string; company: string | null; similarity: number }[];
  stated_experience_months: number;
  roles_without_dates: number;
  alignment: { key: string; label: string; status: string; message: string }[];
  counts: Record<EvidenceStatus, number>;
  explanation: string;
  note: string;
};

export type FitCounts = Record<
  string,
  { total: number; confirmed: number; unconfirmed: number; missing: number }
>;

export type SkillGaps = {
  target_titles: string[];
  basis: "preferences" | "latest_role" | "none";
  jobs_considered: number;
  insufficient_market_data: boolean;
  skills: (FitSkill & { jobs: number; share: number })[];
  note: string;
};

export type CompletenessSection = {
  key: string;
  label: string;
  weight: number;
  done: boolean;
  detail: string;
  action: string;
};

export type Completeness = {
  score: number;
  sections: CompletenessSection[];
  pending_review_items: number;
  unconfirmed_skills: number;
  evidenced_skills: number;
  explanation: string;
  improvements: { label: string; detail: string; action: string }[];
};

export const STATUS_LABELS: Record<string, string> = {
  confirmed: "Confirmed",
  unconfirmed: "From resume, not confirmed",
  missing: "Not in your profile",
  partial: "Partly shown",
  undetermined: "Can’t be checked",
};

export const STATUS_ICONS: Record<string, string> = {
  confirmed: "✓",
  unconfirmed: "?",
  missing: "–",
  partial: "◐",
  undetermined: "·",
};

export type FieldType = "text" | "textarea" | "date" | "checkbox" | "select" | "lines" | "csv";

export type FieldSpec = {
  name: string;
  label: string;
  type: FieldType;
  required?: boolean;
  max?: number;
  options?: { value: string; label: string }[];
  hint?: string;
};

export type KindSpec = {
  kind: "experience" | "education" | "certifications" | "projects" | "languages";
  title: string;
  singular: string;
  anchor: string;
  fields: FieldSpec[];
  summary: (data: Record<string, unknown>) => string;
};

const str = (v: unknown) => (typeof v === "string" ? v : "");
const year = (v: unknown) => str(v).slice(0, 7);

export const LANGUAGE_LEVELS = [
  { value: "", label: "Not stated" },
  { value: "basic", label: "Basic" },
  { value: "conversational", label: "Conversational" },
  { value: "professional", label: "Professional" },
  { value: "native", label: "Native or bilingual" },
];

export const SKILL_LEVELS = [
  { value: "", label: "Not stated" },
  { value: "beginner", label: "Beginner" },
  { value: "intermediate", label: "Intermediate" },
  { value: "advanced", label: "Advanced" },
  { value: "expert", label: "Expert" },
];

export const AVAILABILITY = [
  { value: "", label: "Not stated" },
  { value: "immediately", label: "Immediately" },
  { value: "two_weeks", label: "Within two weeks" },
  { value: "one_month", label: "Within a month" },
  { value: "three_months", label: "Within three months" },
  { value: "not_looking", label: "Not looking right now" },
];

export const KINDS: KindSpec[] = [
  {
    kind: "experience",
    title: "Work experience",
    singular: "role",
    anchor: "experience",
    fields: [
      { name: "title", label: "Job title", type: "text", required: true, max: 200 },
      { name: "company", label: "Company", type: "text", max: 200 },
      { name: "location", label: "Location", type: "text", max: 200 },
      { name: "start_date", label: "Start date", type: "date" },
      { name: "end_date", label: "End date", type: "date" },
      { name: "is_current", label: "I work here now", type: "checkbox" },
      { name: "description", label: "Responsibilities", type: "textarea", max: 4000 },
      {
        name: "achievements",
        label: "Achievements",
        type: "lines",
        hint: "One per line.",
      },
    ],
    summary: (d) =>
      [
        str(d.company),
        [year(d.start_date), d.is_current ? "now" : year(d.end_date)].filter(Boolean).join(" – "),
      ]
        .filter(Boolean)
        .join(" · "),
  },
  {
    kind: "education",
    title: "Education and training",
    singular: "entry",
    anchor: "education",
    fields: [
      { name: "institution", label: "Institution", type: "text", required: true, max: 200 },
      { name: "qualification", label: "Qualification", type: "text", max: 200 },
      { name: "field_of_study", label: "Field of study", type: "text", max: 200 },
      { name: "start_date", label: "Start date", type: "date" },
      { name: "end_date", label: "End date", type: "date" },
      { name: "grade", label: "Grade", type: "text", max: 80 },
    ],
    summary: (d) => [str(d.qualification), year(d.end_date)].filter(Boolean).join(" · "),
  },
  {
    kind: "certifications",
    title: "Certifications",
    singular: "certification",
    anchor: "certifications",
    fields: [
      { name: "name", label: "Name", type: "text", required: true, max: 200 },
      { name: "issuer", label: "Issuer", type: "text", max: 200 },
      { name: "issued_on", label: "Issued", type: "date" },
      { name: "expires_on", label: "Expires", type: "date" },
      { name: "credential_url", label: "Credential link", type: "text", max: 2048 },
    ],
    summary: (d) => [str(d.issuer), year(d.issued_on)].filter(Boolean).join(" · "),
  },
  {
    kind: "projects",
    title: "Projects and portfolio",
    singular: "project",
    anchor: "projects",
    fields: [
      { name: "name", label: "Name", type: "text", required: true, max: 200 },
      { name: "url", label: "Link", type: "text", max: 2048 },
      { name: "description", label: "Description", type: "textarea", max: 4000 },
      { name: "skills", label: "Skills used", type: "csv", hint: "Comma-separated." },
    ],
    summary: (d) => str(d.url),
  },
  {
    kind: "languages",
    title: "Languages",
    singular: "language",
    anchor: "languages",
    fields: [
      { name: "language", label: "Language", type: "text", required: true, max: 80 },
      { name: "proficiency", label: "Proficiency", type: "select", options: LANGUAGE_LEVELS },
    ],
    summary: (d) => LANGUAGE_LEVELS.find((l) => l.value === d.proficiency)?.label ?? "",
  },
];

export const SECTION_LABELS: Record<string, string> = {
  contact: "Link",
  headline: "Headline",
  summary: "Summary",
  experience: "Experience",
  education: "Education",
  certification: "Certification",
  project: "Project",
  skill: "Skill",
  language: "Language",
};

export const WARNING_LABELS: Record<string, string> = {
  no_sections_found:
    "No section headings (Experience, Education, Skills…) were recognised, so little could be extracted.",
  no_experience_section: "No experience section was found.",
  no_experience_entries:
    "An experience section was found, but no roles with dates could be recognised. Add them by hand.",
  no_education_entries: "An education section was found, but no entries could be recognised.",
  contact_details_not_kept:
    "Email addresses and phone numbers in the file were not kept: your profile does not store them.",
  same_text_as_earlier_import: "This file has the same text as a resume you imported before.",
  nothing_recognized: "Nothing could be extracted automatically. Add your details by hand.",
};

/** Turn a form field value into the API's JSON shape. */
export function fieldValue(
  spec: FieldSpec,
  raw: FormDataEntryValue | null,
  checked: boolean,
): unknown {
  if (spec.type === "checkbox") return checked;
  const value = typeof raw === "string" ? raw.trim() : "";
  if (spec.type === "lines")
    return value
      .split("\n")
      .map((v) => v.trim())
      .filter(Boolean);
  if (spec.type === "csv")
    return value
      .split(",")
      .map((v) => v.trim())
      .filter(Boolean);
  return value === "" ? null : value;
}

/** A record value as the text shown in a form input. */
export function inputText(spec: FieldSpec, value: unknown): string {
  if (Array.isArray(value)) return value.join(spec.type === "csv" ? ", " : "\n");
  return typeof value === "string" ? value : "";
}

export function percent(share: number): string {
  return `${Math.round(share * 100)}%`;
}
