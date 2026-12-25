import Link from "next/link";

import { AvailabilityForm } from "@/components/AvailabilityForm";
import { PageHead, Panel } from "@/components/ui";
import { me } from "@/lib/api/server";
import { EMPLOYMENT_TYPE_LABELS, SENIORITY_LABELS, WORK_MODE_LABELS } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { MAX_PROFILES } from "@/lib/preferences";
import { countryName, REMOTE_AREA_LABELS } from "@/lib/places";

export const metadata = { title: "Career preferences" };

type Criteria = {
  titles?: string[];
  alternative_titles?: string[];
  countries?: string[];
  remote_areas?: string[];
  locations?: string[];
  work_modes?: string[];
  employment_types?: string[];
  seniorities?: string[];
  willing_to_relocate?: boolean;
  salary?: {
    minimum?: string | null;
    maximum?: string | null;
    currency?: string;
    period?: string;
  } | null;
};

function Line({ label, values }: { label: string; values: string[] }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{values.length ? values.join(", ") : <span className="muted">Not set</span>}</dd>
    </>
  );
}

export default async function CareerPreferencesPage() {
  await requireLinkedAccount("/profile/preferences");
  const [profile, preferences] = await Promise.all([me.profile(), me.preferences()]);
  const main = preferences.find((p) => p.is_default) ?? null;
  const others = preferences.filter((p) => p !== main);
  const c = (main?.criteria ?? {}) as Criteria;
  const label = (map: Record<string, string>, values?: string[]) =>
    (values ?? []).map((v) => map[v] ?? v);
  return (
    <div className="stack narrow">
      <PageHead title="Career preferences" lede="The roles you want, and when you could start." />
      <Panel
        title="What you are looking for"
        id="targets-title"
        action={
          main ? (
            <Link
              className="button button--small button--secondary"
              href={`/preferences?edit=${main.id}`}
            >
              Edit preferences
            </Link>
          ) : undefined
        }
      >
        <p className="small muted">
          These come from your main preference profile, which also drives your matches and alerts,
          so there is one set of preferences to keep up to date.
        </p>
        {main ? (
          <>
            <dl className="deflist deflist--wide small">
              <Line
                label="Target titles"
                values={[...(c.titles ?? []), ...(c.alternative_titles ?? [])]}
              />
              <Line label="Countries" values={(c.countries ?? []).map(countryName)} />
              <Line label="Remote, open to" values={label(REMOTE_AREA_LABELS, c.remote_areas)} />
              <Line label="Locations" values={c.locations ?? []} />
              <Line label="Work mode" values={label(WORK_MODE_LABELS, c.work_modes)} />
              <Line
                label="Employment type"
                values={label(EMPLOYMENT_TYPE_LABELS, c.employment_types)}
              />
              <Line label="Seniority" values={label(SENIORITY_LABELS, c.seniorities)} />
              <Line
                label="Relocation"
                values={[c.willing_to_relocate ? "Open to relocating" : "Not stated"]}
              />
              <Line
                label="Salary"
                values={
                  c.salary
                    ? [
                        `${c.salary.minimum ?? "…"}–${c.salary.maximum ?? "…"} ${c.salary.currency ?? ""} per ${c.salary.period ?? "year"}`,
                      ]
                    : []
                }
              />
            </dl>
            <h3>Your profiles</h3>
            <p className="small muted">
              Keep up to {MAX_PROFILES}, one for each kind of job you want. This page shows your
              main one.
            </p>
            <ul className="rows">
              {[main, ...others].map((p) => (
                <li key={p.id} className="item">
                  <div className="item__main">
                    <span className="item__title">{p.name}</span>
                    <span className="small muted">
                      {[p.is_default ? "Main" : null, p.is_active ? "Active" : "Inactive"]
                        .filter(Boolean)
                        .join(", ")}
                    </span>
                  </div>
                  <Link
                    className="button button--small button--secondary"
                    href={`/preferences?edit=${p.id}`}
                  >
                    Edit<span className="visually-hidden"> {p.name}</span>
                  </Link>
                </li>
              ))}
            </ul>
            <div className="row">
              {preferences.length < MAX_PROFILES ? (
                <Link className="button" href="/preferences?new=1">
                  Add another profile
                </Link>
              ) : null}
              <Link href="/preferences">Manage profiles</Link>
            </div>
          </>
        ) : (
          <p>
            You have no preferences yet.{" "}
            <Link href="/preferences?new=1">Set your target roles</Link>.
          </p>
        )}
      </Panel>
      <AvailabilityForm profile={profile} />
    </div>
  );
}
