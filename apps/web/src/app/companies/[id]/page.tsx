import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";

import { HideableJob, HideJobButton, HideJobs } from "@/components/HideJobs";
import { JobCard } from "@/components/JobCard";
import { Pagination } from "@/components/Pagination";
import { SaveJobButton } from "@/components/SaveJobButton";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { getCompany, me, searchJobs, sessionToken } from "@/lib/api/server";
import { ApiError } from "@/lib/api/errors";
import { pageHref, type RawParams } from "@/lib/search";

type Props = { params: Promise<{ id: string }>; searchParams: Promise<RawParams> };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const loadCompany = cache(async (id: string) => {
  if (!UUID.test(id)) return null;
  try {
    return await getCompany(id, await sessionToken());
  } catch (caught) {
    if (caught instanceof ApiError && (caught.status === 404 || caught.status === 422)) return null;
    throw caught;
  }
});

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const company = await loadCompany((await params).id);
  if (!company) return { title: "Company not found", robots: { index: false } };
  return {
    title: `Jobs at ${company.name}`,
    alternates: { canonical: `/companies/${company.id}` },
  };
}

export default async function CompanyPage({ params, searchParams }: Props) {
  const { id } = await params;
  const company = await loadCompany(id);
  if (!company) notFound();
  const raw = await searchParams;
  const query = new URLSearchParams({ company_id: company.id, sort: "recent", limit: "20" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const token = await sessionToken();
  const page = await searchJobs(query, token);
  const saved = token && page.items.length ? await me.savedIds() : new Set<string>();
  const website =
    company.website_url && /^https?:\/\//i.test(company.website_url) ? company.website_url : null;
  const now = new Date();
  return (
    <HideJobs>
      <PageHead
        title={company.name}
        crumbs={[{ href: "/jobs", label: "All jobs" }]}
        lede={
          <>
            {company.open_jobs} open job{company.open_jobs === 1 ? "" : "s"}
            {website ? (
              <>
                {", "}
                <a href={website} target="_blank" rel="noopener noreferrer nofollow">
                  Company website
                </a>
              </>
            ) : null}
          </>
        }
      />
      {page.items.length === 0 ? (
        <EmptyState title="No open jobs">
          <p>This company has no open jobs on SCREED right now.</p>
        </EmptyState>
      ) : (
        <>
          <ul className="list-plain job-list">
            {page.items.map((job) => (
              <HideableJob key={job.id} id={job.id}>
                <JobCard
                  job={job}
                  now={now}
                  actions={
                    token ? (
                      <>
                        <SaveJobButton jobId={job.id} initiallySaved={saved.has(job.id)} />
                        <HideJobButton jobId={job.id} title={job.title} />
                      </>
                    ) : null
                  }
                />
              </HideableJob>
            ))}
          </ul>
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={`/companies/${company.id}`}
            nextHref={
              page.next_cursor
                ? pageHref(`/companies/${company.id}`, new URLSearchParams(), page.next_cursor)
                : null
            }
          />
        </>
      )}
    </HideJobs>
  );
}
