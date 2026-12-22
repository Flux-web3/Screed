import Link from "next/link";

import { JobCard } from "@/components/JobCard";
import { capabilities, searchJobs } from "@/lib/api/server";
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

const FEATURES = [
  {
    icon: "💬",
    title: "Lives in Telegram",
    body: "Search, save and track jobs right in the chat. Your Telegram account is your login.",
  },
  {
    icon: "📱",
    title: "A full app inside Telegram",
    body: "The Mini App holds your matches, applications, interview prep and documents.",
  },
  {
    icon: "🧭",
    title: "Matches you can trust",
    body: "Every match is explained against your preferences. Unknown salaries stay unknown.",
  },
  {
    icon: "🔔",
    title: "Alerts on your terms",
    body: "Telegram alerts only — choose how often, set a minimum score and quiet hours.",
  },
];

export default async function HomePage() {
  const [jobs, caps] = await Promise.all([latestJobs(), capabilities()]);
  const bot = caps?.telegram_bot_username?.replace(/^@/, "");
  const now = new Date();
  return (
    <>
      <section className="hero" aria-labelledby="hero-title">
        <span className="hero__eyebrow">Telegram-first job discovery</span>
        <h1 id="hero-title">
          Find work that fits. <em>Right in Telegram.</em>
        </h1>
        <p>
          SCREED finds verified jobs, explains why each one fits you, and keeps your applications,
          interview prep and documents together — in a Telegram bot and Mini App.
        </p>
        <div className="hero__actions">
          {bot ? (
            <a className="button button--telegram" href={`https://t.me/${bot}`}>
              Start in Telegram
            </a>
          ) : null}
          <Link className="button button--secondary" href="/login">
            Sign in on the web
          </Link>
        </div>
        <form
          className="search-bar row"
          method="get"
          action="/jobs"
          role="search"
          style={{ marginTop: 32 }}
        >
          <label htmlFor="home-q" className="visually-hidden">
            Search jobs
          </label>
          <input
            id="home-q"
            name="q"
            type="search"
            placeholder="Search jobs — title, skill or company"
            maxLength={200}
            style={{ flex: 1 }}
          />
          <button className="button" type="submit">
            Search
          </button>
        </form>
      </section>

      <section aria-labelledby="how">
        <h2 id="how" className="visually-hidden">
          How SCREED works
        </h2>
        <div className="features">
          {FEATURES.map((feature) => (
            <div key={feature.title} className="feature">
              <div className="feature__icon" aria-hidden="true">
                {feature.icon}
              </div>
              <h3>{feature.title}</h3>
              <p>{feature.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="latest">
        <div className="section-head">
          <h2 id="latest">Latest jobs</h2>
          <Link href="/jobs">See all</Link>
        </div>
        {jobs === null ? (
          <p className="notice notice--error" role="alert">
            Jobs could not be loaded right now. <Link href="/jobs">Try the job search</Link>.
          </p>
        ) : jobs.length === 0 ? (
          <div className="empty-state">
            <h3>No listings yet</h3>
            <p className="muted">
              SCREED only shows jobs from sources it is allowed to use, and none are live yet. Start
              the bot to be ready when they arrive.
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
    </>
  );
}
