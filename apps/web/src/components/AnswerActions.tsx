"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { StarAnswer } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

/** Make a job-specific version for a plan, or delete the answer. */
export function AnswerActions({
  answer,
  plans,
}: {
  answer: StarAnswer;
  plans: { id: string; title: string }[];
}) {
  const router = useRouter();
  const [plan, setPlan] = useState(plans[0]?.id ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function adapt() {
    setBusy(true);
    setError(null);
    try {
      const copy = await api<StarAnswer>(
        `me/prep/answers/${answer.id}/adapt?plan_id=${encodeURIComponent(plan)}`,
        { method: "POST" },
      );
      router.push(`/prep/answers/${copy.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm("Delete this answer? Questions linked to it are kept.")) return;
    setBusy(true);
    try {
      await api(`me/prep/answers/${answer.id}`, { method: "DELETE" });
      router.push("/prep/answers");
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <section className="card stack" aria-labelledby="h-reuse" style={{ gap: 8 }}>
      <h2 id="h-reuse" style={{ fontSize: "1.05rem", margin: 0 }}>
        Reuse
      </h2>
      {!answer.plan_id && plans.length > 0 && (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <label htmlFor="adapt-plan">Make a version for</label>
          <select id="adapt-plan" value={plan} onChange={(e) => setPlan(e.target.value)}>
            {plans.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="button button--small"
            disabled={busy || !plan}
            onClick={() => void adapt()}
          >
            Create job-specific version
          </button>
        </div>
      )}
      <p className="small muted">
        Link this answer to questions in any plan from the plan page. Editing a job-specific version
        leaves the library answer unchanged.
      </p>
      {error && (
        <p role="alert" className="notice notice--error">
          {error}
        </p>
      )}
      <button
        type="button"
        className="button button--danger button--small"
        disabled={busy}
        onClick={() => void remove()}
      >
        Delete answer
      </button>
    </section>
  );
}
