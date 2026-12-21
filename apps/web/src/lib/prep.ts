/** Labels and helpers for interview preparation. */

export const CATEGORIES = [
  { value: "behavioural", label: "Behavioural" },
  { value: "technical", label: "Technical and role-specific" },
  { value: "situational", label: "Situational and problem-solving" },
  { value: "collaboration", label: "Leadership, communication and collaboration" },
  { value: "experience", label: "Experience and career history" },
] as const;

export type Category = (typeof CATEGORIES)[number]["value"];

export function categoryLabel(value: string): string {
  return CATEGORIES.find((c) => c.value === value)?.label ?? value;
}

export const EVIDENCE_LABELS: Record<string, string> = {
  job: "Job title",
  job_skill: "Skill in the listing",
  responsibility: "Responsibility in the listing",
  qualification: "Qualification in the listing",
  listing_text: "Wording in the listing",
  experience: "Your experience",
  project: "Your project",
  skill: "Your skill",
};

export const SKILL_STATUS: Record<string, string> = {
  confirmed: "In your profile",
  unconfirmed: "From resume, not confirmed",
  missing: "Not in your profile",
};

export const CRITERION_LABELS: Record<string, string> = {
  relevance: "Relevance",
  structure: "Structure",
  specificity: "Specificity",
  ownership: "Ownership",
  outcome: "Outcome",
  evidence: "Evidence",
};

export type CoachNote = {
  criterion: string;
  status: "good" | "improve";
  message: string;
  source: string;
};

export function asNotes(value: unknown): CoachNote[] {
  return Array.isArray(value) ? (value as CoachNote[]) : [];
}

export function progressText(p: { tasks_done: number; tasks_total: number }): string {
  return `${p.tasks_done} of ${p.tasks_total} tasks done`;
}

export function progressShare(p: { tasks_done: number; tasks_total: number }): number {
  return p.tasks_total ? p.tasks_done / p.tasks_total : 0;
}

export const RULES_NOTE =
  "Suggestions come from fixed rules applied to your own text and the listing, not from AI. They never add facts, figures or experience.";
