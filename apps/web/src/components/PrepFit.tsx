"use client";
/** What the employer asks for next to what the user can show. */
import Link from "next/link";

import type { PrepPlanDetail } from "@/lib/api/types";
import { FIT_CATEGORY, FIT_IMPORTANCE } from "@/lib/prep";
import { formatDate } from "@/lib/format";

import { Tick } from "./ui";

type Call = (path: string, init: { method: string }, done?: string) => Promise<unknown>;

/** Says when the description the plan rests on is missing, changed, closed or old. */
export function ListingState({
  plan,
  call,
  busy,
}: {
  plan: PrepPlanDetail;
  call: Call;
  busy: boolean;
}) {
  const { state, message, checked_at } = plan.listing;
  const base = `me/prep/plans/${plan.id}`;
  if (state === "current")
    return (
      <p className="small muted">
        {message}
        {checked_at ? ` Checked ${formatDate(checked_at)}.` : ""}
      </p>
    );
  return (
    <div className="notice notice--warning" role="group" aria-label="The job description">
      <p>{message}</p>
      <span className="row">
        {state === "missing" && plan.application_id ? (
          <Link
            className="button button--small button--secondary"
            href={`/applications/${plan.application_id}#vacancy`}
          >
            Add the job description
          </Link>
        ) : null}
        {state === "changed" ? (
          <button
            type="button"
            className="button button--small"
            disabled={busy}
            onClick={() => void call(`${base}/refresh`, { method: "POST" }, "Plan updated.")}
          >
            Update the plan
          </button>
        ) : null}
        {state === "closed" || state === "old" ? (
          <button
            type="button"
            className="button button--small button--secondary"
            disabled={busy}
            onClick={() =>
              void call(`${base}/confirm-listing`, { method: "POST" }, "Thank you. Noted.")
            }
          >
            It is still right
          </button>
        ) : null}
      </span>
    </div>
  );
}

const GROUPS = [
  ["skills", "Skills"],
  ["experience", "Experience"],
  ["qualifications", "Qualifications"],
  ["other", "Other requirements"],
] as const;

export function PrepFit({ plan }: { plan: PrepPlanDetail }) {
  const { fit } = plan;
  if (!fit.items.length) return null;
  return (
    <div className="stack stack--tight" role="group" aria-label="Your fit for this role">
      <h3>Your strengths and gaps</h3>
      <p className="small">
        <b>{fit.strengths} you can show</b>, {fit.gaps} to prepare for.{" "}
        <span className="muted">
          Compared with your profile
          {fit.document ? (
            <>
              {" "}
              and{" "}
              <Link href={`/documents/${fit.document.id}`}>
                {fit.document.title} (version {fit.document.version})
              </Link>
            </>
          ) : plan.application_id ? (
            ". Choose a resume in the application to compare that too"
          ) : null}
          .
        </span>
      </p>
      {GROUPS.map(([group, label]) => {
        const items = fit.items.filter((i) => i.group === group);
        if (!items.length) return null;
        return (
          <div key={group}>
            <h4 className="small muted">{label}</h4>
            <ul className="explain" aria-label={`${label} they ask for`}>
              {items.map((item) => (
                <li key={`${item.importance}-${item.text}`} className="with-tick small">
                  <Tick status={FIT_CATEGORY[item.category]!.tick}>
                    {FIT_CATEGORY[item.category]!.icon}
                  </Tick>
                  <div>
                    <strong>{item.text}</strong>
                    <p className="muted">
                      {[
                        FIT_IMPORTANCE[item.importance],
                        FIT_CATEGORY[item.category]!.label,
                        item.detail,
                        item.evidence
                          .slice(0, 2)
                          .map((e) => String((e as { label?: string }).label ?? ""))
                          .filter(Boolean)
                          .join("; "),
                      ]
                        .filter(Boolean)
                        .join(". ")}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      <p className="small muted">{fit.note}</p>
    </div>
  );
}
