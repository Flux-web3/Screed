"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { PracticeSessionDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { CATEGORIES } from "@/lib/prep";

/** Which questions, and how many. Shared with the plan page. */
export function PracticeOptions({ prefix }: { prefix: string }) {
  return (
    <div className="grid-2 grid-2--tight">
      <div className="field">
        <label htmlFor={`${prefix}-category`}>Questions</label>
        <select id={`${prefix}-category`} name="category" defaultValue="mixed">
          <option value="mixed">Mixed</option>
          {CATEGORIES.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${prefix}-count`}>How many</label>
        <select id={`${prefix}-count`} name="count" defaultValue="5">
          {[3, 5, 8, 10].map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

/** Start a session for a plan, or a general one with common questions. */
export function PracticeStart({ plans }: { plans: { id: string; title: string }[] }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const plan = String(data.get("plan") ?? "");
    setBusy(true);
    setError(null);
    try {
      const session = await api<PracticeSessionDetail>("me/prep/practice", {
        method: "POST",
        body: {
          plan_id: plan || null,
          category: String(data.get("category")),
          count: Number(data.get("count")),
        },
      });
      router.push(`/prep/practice/${session.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <form
      className="panel form"
      onSubmit={(e) => void start(e)}
      aria-label="Start a practice session"
    >
      <h2>New session</h2>
      <div className="field">
        <label htmlFor="ps-plan">Role</label>
        <select id="ps-plan" name="plan" defaultValue={plans[0]?.id ?? ""}>
          {plans.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title}
            </option>
          ))}
          <option value="">General practice (common questions)</option>
        </select>
      </div>
      <PracticeOptions prefix="ps" />
      {error && (
        <p role="alert" className="notice notice--error">
          {error}
        </p>
      )}
      <button className="button" disabled={busy}>
        Start practice
      </button>
    </form>
  );
}
