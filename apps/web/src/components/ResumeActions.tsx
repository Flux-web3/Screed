"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { ResumeDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

/** Rename (version label) or delete an imported resume. */
export function ResumeActions({ resume }: { resume: ResumeDetail }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  async function rename() {
    const label = window.prompt("Name this resume version", resume.label ?? "");
    if (label === null) return;
    try {
      await api(`me/resumes/${resume.id}`, {
        method: "PATCH",
        body: { label: label.trim() || null },
      });
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  async function remove(removeRecords: boolean) {
    const question = removeRecords
      ? "Delete this import AND every profile record you accepted from it?"
      : "Delete this import? Records you accepted stay in your profile.";
    if (!window.confirm(question)) return;
    try {
      await api(`me/resumes/${resume.id}${removeRecords ? "?remove_records=true" : ""}`, {
        method: "DELETE",
      });
      router.push("/profile/resume");
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  return (
    <section className="panel panel--quiet" aria-label="Manage this import">
      <div className="row">
        <button
          className="button button--small button--secondary"
          type="button"
          onClick={() => void rename()}
        >
          Name this version
        </button>
        <button
          className="button button--small button--danger"
          type="button"
          onClick={() => void remove(false)}
        >
          Delete import
        </button>
        <button
          className="button button--small button--danger"
          type="button"
          onClick={() => void remove(true)}
        >
          Delete import and its records
        </button>
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
    </section>
  );
}
