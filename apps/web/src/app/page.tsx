import Link from "next/link";

import { JobCard } from "@/components/JobCard";
import {
  JourneyHexagon,
  MatchDemo,
  PipelineDemo,
  PrepDemo,
  TelegramDemo,
  WorkspacePreview,
} from "@/components/Landing";
import { SearchBar } from "@/components/SearchBar";
import { capabilities, searchJobs, sessionToken } from "@/lib/api/server";
import type { JobSummary } from "@/lib/api/types";

export const metadata = { alternates: { canonical: "/" } };

async function latestJobs(): Promise<JobSummary[] | null> {
  try {
    const page = await searchJobs(new URLSearchParams({ sort: "recent", limit: "5" }));
    return page.items;
  } catch {
    return null;
  }
}

const CHAPTERS = [
  {
    title: "Matches that show their reasoning",
    body: [
      "Tell SCREED the roles, places and working arrangements you want. It ranks open jobs against them and shows the reasons behind every score.",
      "When a listing leaves something out, such as salary, SCREED says so. It never fills the gap with a guess.",
    ],
    Demo: MatchDemo,
  },
  {
    title: "Every application, from first click to offer",
    body: [
      "Track a job from its page or add one you found elsewhere. Move it through the pipeline as things happen, and keep contacts, notes and interview dates with it.",
      "Set a follow-up date, and turn on Telegram reminders if you want to be told when it is time.",
    ],
    Demo: PipelineDemo,
  },
  {
    title: "Walk into the interview prepared",
    body: [
      "Each plan starts from the role's requirements and lines them up with your own experience, so you know which story to tell for which question.",
      "Write STAR answers, keep them in a library, and practise in writing before the day.",
    ],
    Demo: PrepDemo,
  },
  {
    title: "It lives in Telegram, too",
    body: [
      "Alerts arrive as Telegram messages: how often, above which score, and never during your quiet hours.",
      "The Mini App opens the same workspace inside Telegram, with the same account and the same data.",
    ],
    Demo: TelegramDemo,
  },
];

const PROMISES = [
  [
    "Approved sources only",
    "Every listing comes from a source SCREED is allowed to use, and links to the original posting.",
  ],
  [
    "Nothing applied on your behalf",
    "Saving a job never marks it as applied. You apply on the employer's own page.",
  ],
  [
    "Your resume file is not kept",
    "It is read on SCREED's server, you review what was found, and the file is discarded.",
  ],
  [
    "Documents from your own record",
    "Drafts use only what is in your profile, and every line shows where it came from.",
  ],
] as const;

export default async function HomePage() {
  const [jobs, caps, token] = await Promise.all([latestJobs(), capabilities(), sessionToken()]);
  const bot = caps?.telegram_bot_username?.replace(/^@/, "");
  const now = new Date();
  const actions = token ? (
    <Link className="button button--large" href="/dashboard">
      Go to your dashboard
    </Link>
  ) : (
    <>
      {bot ? (
        <a className="button button--large button--telegram" href={`https://t.me/${bot}`}>
          Start in Telegram
        </a>
      ) : null}
      <Link className={`button button--large ${bot ? "button--secondary" : ""}`} href="/register">
        {bot ? "Create account on the web" : "Create your account"}
      </Link>
    </>
  );
  return (
    <>
      <section className="hero stage-navy full-bleed" aria-labelledby="hero-title">
        <div className="hero__grid">
          <div>
            <h1 id="hero-title">Find work that fits, and see it through.</h1>
            <p className="hero__lede">
              SCREED finds verified jobs, explains why each one suits you, and stays with you
              through applications and interviews. On the web and in Telegram.
            </p>
            <div className="hero__actions">{actions}</div>
            <SearchBar id="home-q" />
          </div>
          <JourneyHexagon />
        </div>
      </section>

      <section className="landing-block stack stack--loose" aria-labelledby="workspace-title">
        <div className="stack stack--tight">
          <h2 id="workspace-title" className="landing-title">
            Open it, and know what to do next
          </h2>
          <p className="muted">
            Your dashboard starts with the one step that matters most today. Your applications, best
            matches and preparation sit right below it.
          </p>
        </div>
        <WorkspacePreview />
      </section>

      <section id="how" className="path" aria-labelledby="how-title">
        <h2 id="how-title" className="landing-title">
          One path, from the first search to the offer
        </h2>
        <ol>
          {CHAPTERS.map(({ title, body, Demo }) => (
            <li key={title}>
              <div className="path__text">
                <h3>{title}</h3>
                {body.map((text) => (
                  <p key={text}>{text}</p>
                ))}
              </div>
              <Demo />
            </li>
          ))}
        </ol>
      </section>

      <section className="stack landing-block" aria-labelledby="latest">
        <div className="section-head">
          <h2 id="latest" className="landing-title">
            Latest jobs
          </h2>
          <Link href="/jobs">See all jobs</Link>
        </div>
        {jobs === null ? (
          <p className="notice notice--error" role="alert">
            Jobs could not be loaded right now. <Link href="/jobs">Try the job search</Link>.
          </p>
        ) : jobs.length === 0 ? (
          <div className="empty-state">
            <h3>No listings yet</h3>
            <p>
              SCREED only shows jobs from sources it is allowed to use, and none are live yet.
              Create an account to be ready when they arrive.
            </p>
          </div>
        ) : (
          <ul className="list-plain job-list">
            {jobs.map((job) => (
              <li key={job.id}>
                <JobCard job={job} now={now} />
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="stack landing-block" aria-labelledby="promise">
        <h2 id="promise" className="landing-title">
          What you can count on
        </h2>
        <ul className="promise">
          {PROMISES.map(([title, body]) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{body}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="closing stage-navy full-bleed" aria-labelledby="closing">
        <h2 id="closing" className="landing-title">
          Start with one job worth applying for.
        </h2>
        <div className="row">{actions}</div>
      </section>
    </>
  );
}
