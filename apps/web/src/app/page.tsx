import Link from "next/link";

import { JobCard } from "@/components/JobCard";
import { searchJobs } from "@/lib/api/server";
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

export default async function HomePage() {
  const jobs = await latestJobs();
  const now = new Date();
  return (
    <>
      <section className="hero" aria-labelledby="hero-title">
        <h1 id="hero-title">Find work that fits — and know why it fits.</h1>
        <p>
          SCREED gathers listings from approved sources, keeps only the facts each source states,
          and explains how every job matches your preferences. Get alerts on Telegram when a strong
          match appears.
        </p>
        <form className="search-bar" method="get" action="/jobs" role="search">
          <label htmlFor="home-q" className="visually-hidden">
            Search jobs
          </label>
          <input
            id="home-q"
            name="q"
            type="search"
            placeholder="Job title, skill or company"
            maxLength={200}
          />
          <button className="button" type="submit">
            Search
          </button>
        </form>
        <p className="row" style={{ marginTop: 16 }}>
          <Link className="button button--secondary" href="/register">
            Create a free account
          </Link>
          <Link href="/miniapp">Open in Telegram</Link>
        </p>
      </section>

      <section aria-labelledby="how" className="grid-2" style={{ marginBottom: 32 }}>
        <h2 id="how" className="visually-hidden">
          How SCREED works
        </h2>
        <div className="card">
          <h3>Verified sources</h3>
          <p>Listings link back to the original posting. Unknown salaries stay unknown.</p>
        </div>
        <div className="card">
          <h3>Explained matches</h3>
          <p>
            Save up to five preference profiles and see what matched, what didn’t and what’s
            missing.
          </p>
        </div>
        <div className="card">
          <h3>Alerts you control</h3>
          <p>Opt in to Telegram alerts, choose how often, set a minimum score and quiet hours.</p>
        </div>
      </section>

      <section aria-labelledby="latest">
        <h2 id="latest">Latest jobs</h2>
        {jobs === null ? (
          <p className="notice notice--error" role="alert">
            Jobs could not be loaded right now. <Link href="/jobs">Try the job search</Link>.
          </p>
        ) : jobs.length === 0 ? (
          <p className="card">
            No jobs are listed yet. SCREED only shows listings from approved sources, and none are
            live yet — check back soon.
          </p>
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
