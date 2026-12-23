import { SkillsManager } from "@/components/SkillsManager";
import { PageHead } from "@/components/ui";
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
      <PageHead
        title="Skills"
        lede="SCREED uses the same standard names as job listings (“Postgres” becomes “postgresql”), so your skills can be compared with what a job asks for. Level and years are only ever what you enter."
      />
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
