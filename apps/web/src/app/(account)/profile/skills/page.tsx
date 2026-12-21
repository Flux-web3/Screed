import { SkillsManager } from "@/components/SkillsManager";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Skills" };

export default async function SkillsPage() {
  await requireLinkedAccount("/profile/skills");
  const [skills, experience, education, projects, certifications] = await Promise.all([
    me.skills(),
    me.profileRecords("experience"),
    me.profileRecords("education"),
    me.profileRecords("projects"),
    me.profileRecords("certifications"),
  ]);
  return (
    <div className="stack">
      <p className="small muted">
        Skills use the same standard names as job listings (for example “Postgres” becomes
        “postgresql”), so they can be compared. Level and years are only what you enter; evidence
        shows where a skill appears in your own roles, projects, education and certifications.
      </p>
      <SkillsManager
        skills={skills}
        experience={experience}
        education={education}
        projects={projects}
        certifications={certifications}
      />
    </div>
  );
}
