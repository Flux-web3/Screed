import Link from "next/link";

import { AvailabilityForm } from "@/components/AvailabilityForm";
import { me } from "@/lib/api/server";
import { EMPLOYMENT_TYPE_LABELS, SENIORITY_LABELS, WORK_MODE_LABELS } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Career preferences" };

type Criteria = {
  titles?: string[];
  alternative_titles?: string[];
  countries?: string[];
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
  const c = (main?.criteria ?? {}) as Criteria;
  const label = (map: Record<string, string>, values?: string[]) =>
    (values ?? []).map((v) => map[v] ?? v);
  return (
    <div className="stack">
      <section className="card stack" aria-labelledby="targets-title">
        <h2 id="targets-title" style={{ fontSize: "1.1rem", margin: 0 }}>
          What you are looking for
        </h2>
        <p className="small muted">
          These come from your main preference profile, which also drives your recommendations and
          alerts — there is one set of preferences, edited in one place.
        </p>
        {main ? (
          <>
            <dl className="facts small">
              <Line
                label="Target titles"
                values={[...(c.titles ?? []), ...(c.alternative_titles ?? [])]}
              />
              <Line label="Countries" values={c.countries ?? []} />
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
            <p>
              <Link className="button button--secondary" href="/preferences">
                Edit preferences
              </Link>
            </p>
          </>
        ) : (
          <p>
            You have no preferences yet. <Link href="/preferences">Set your target roles</Link>.
          </p>
        )}
      </section>
      <AvailabilityForm profile={profile} />
    </div>
  );
}
