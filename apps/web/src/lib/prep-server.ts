import type { LinkOption } from "@/components/StarAnswerEditor";
import { me } from "@/lib/api/server";

/** The user's experience, projects and skills, as choices to link an answer to. */
export async function linkOptions(): Promise<LinkOption[]> {
  const [experience, projects, skills] = await Promise.all([
    me.profileRecords("experience"),
    me.profileRecords("projects"),
    me.skills(),
  ]);
  const text = (value: unknown) => (typeof value === "string" ? value : "");
  return [
    ...experience.map((r) => ({
      kind: "experience" as const,
      id: r.id,
      label: text(r.data.title) + (r.data.company ? ` at ${text(r.data.company)}` : ""),
    })),
    ...projects.map((r) => ({ kind: "project" as const, id: r.id, label: text(r.data.name) })),
    ...skills.map((s) => ({ kind: "skill" as const, id: s.id, label: s.name })),
  ];
}
