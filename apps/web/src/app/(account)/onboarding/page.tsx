import Link from "next/link";

import { AlertSettingsForm } from "@/components/AlertSettingsForm";
import { PreferenceManager } from "@/components/PreferenceManager";
import { ProfileIntroForm } from "@/components/ProfileIntroForm";
import { RecordEditor } from "@/components/RecordEditor";
import { ResumeUpload } from "@/components/ResumeUpload";
import { NativeAction } from "@/components/NativeAction";
import { SetupSteps } from "@/components/SetupSteps";
import { SkillsManager } from "@/components/SkillsManager";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { currentStep, neighbours, setupProgress, setupSteps, type StepKey } from "@/lib/onboarding";
import type { Completeness } from "@/lib/profile";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Set up SCREED" };

/**
 * Guided setup. Each step is one of the profile's own forms and saves straight
 * to the account, so nothing is lost by leaving part-way through.
 */
export default async function OnboardingPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/onboarding", searchParams);
  const requested = (await searchParams).step;
  const [completeness, resumes, settings] = await Promise.all([
    me.completeness(),
    me.resumes(),
    me.alertSettings(),
  ]);
  const steps = setupSteps({
    sections: (completeness as Completeness).sections,
    resumes: resumes.length,
    alertsOn: settings.enabled,
  });
  const step = currentStep(steps, typeof requested === "string" ? requested : undefined);
  const { previous, next } = neighbours(steps, step.key);
  const progress = setupProgress(steps);

  return (
    <div className="onboard">
      <aside className="onboard__rail" aria-label="Your setup">
        <p className="onboard__count">
          {progress.done} of {progress.total} required steps done
        </p>
        <SetupSteps steps={steps} current={step.key} />
        <p className="small muted">
          Saved as you go. Leave whenever you like and continue from the same place.
        </p>
      </aside>

      <div className="onboard__step">
        <header className="stack stack--tight">
          <p className="small muted">
            Step {steps.indexOf(step) + 1} of {steps.length}
            {step.optional ? ", optional" : ""}
          </p>
          <h1>{step.title}</h1>
          <p className="onboard__why">{step.why}</p>
        </header>

        <StepBody step={step.key} />

        <nav className="onboard__nav" aria-label="Setup">
          {previous ? (
            <Link className="button button--secondary" href={`/onboarding?step=${previous.key}`}>
              Back
            </Link>
          ) : null}
          <Link className="button button--ghost" href="/dashboard">
            Finish later
          </Link>
          {next ? (
            <Link
              id="setup-next"
              className={`button ${step.done ? "" : "button--secondary"}`}
              href={`/onboarding?step=${next.key}`}
            >
              {step.done ? "Continue" : "Skip for now"}
            </Link>
          ) : (
            <Link
              id="setup-next"
              className="button"
              href={progress.complete ? "/matches" : "/dashboard"}
            >
              {progress.complete ? "See your matches" : "Go to your dashboard"}
            </Link>
          )}
        </nav>
        <NativeAction
          key={step.key}
          target="setup-next"
          text={
            next
              ? step.done
                ? "Continue"
                : "Skip for now"
              : progress.complete
                ? "See your matches"
                : "Go to your dashboard"
          }
        />
      </div>
    </div>
  );
}

async function StepBody({ step }: { step: StepKey }) {
  switch (step) {
    case "connect":
      return (
        <p className="notice notice--success">
          This account is linked to Telegram. You can check or change the link under{" "}
          <Link href="/telegram">Settings</Link>.
        </p>
      );
    case "basics":
      return <ProfileIntroForm profile={await me.profile()} />;
    case "resume": {
      const waiting = (await me.resumes()).filter((r) => r.status === "parsed");
      return (
        <div className="stack">
          {waiting.length ? (
            <div className="notice row row--between">
              <span>
                {waiting.length === 1
                  ? "Your resume was read. Review what was found before it is added."
                  : `${waiting.length} resumes are waiting for your review.`}
              </span>
              <Link
                className="button button--small"
                href={
                  waiting.length === 1 ? `/profile/resume/${waiting[0]!.id}` : "/profile/resume"
                }
              >
                Review
              </Link>
            </div>
          ) : null}
          <ResumeUpload />
        </div>
      );
    }
    case "background": {
      const [experience, education] = await Promise.all([
        me.profileRecords("experience"),
        me.profileRecords("education"),
      ]);
      return (
        <div className="stack">
          <RecordEditor kind="experience" records={experience} />
          <RecordEditor kind="education" records={education} />
        </div>
      );
    }
    case "skills": {
      const [skills, experience, education, projects, certifications] = await Promise.all([
        me.skills(),
        me.profileRecords("experience"),
        me.profileRecords("education"),
        me.profileRecords("projects"),
        me.profileRecords("certifications"),
      ]);
      return (
        <SkillsManager
          skills={skills}
          experience={experience}
          education={education}
          projects={projects}
          certifications={certifications}
        />
      );
    }
    case "targets": {
      const profiles = await me.preferences();
      return <PreferenceManager profiles={profiles} startOpen={profiles.length === 0} />;
    }
    case "alerts":
      return <AlertSettingsForm settings={await me.alertSettings()} telegramLinked />;
  }
}
