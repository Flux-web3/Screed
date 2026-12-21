"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { errorFromBody } from "@/lib/api/errors";
import type { ResumeDetail } from "@/lib/api/types";

const MAX = 2 * 1024 * 1024;
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/** Upload a PDF or DOCX; the server extracts its text and discards the file. */
export function ResumeUpload() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem("file") as HTMLInputElement;
    const file = input.files?.[0];
    setError(null);
    setDuplicate(null);
    if (!file) return setError("Choose a PDF or Word (.docx) file.");
    if (file.size > MAX) return setError("The file is larger than 2 MB.");
    const lower = file.name.toLowerCase();
    if (!lower.endsWith(".pdf") && !lower.endsWith(".docx")) {
      return setError("Only PDF and Word (.docx) files are supported.");
    }
    setBusy(true);
    try {
      const response = await fetch("/api/resume", {
        method: "POST",
        headers: {
          "Content-Type": lower.endsWith(".pdf") ? "application/pdf" : DOCX,
          "X-Filename": file.name.slice(0, 200).replace(/[^\x20-\x7E]/g, "_"),
          "X-Screed-CSRF": "1",
        },
        body: file,
        credentials: "same-origin",
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const failure = errorFromBody(response.status, body);
        if (failure.code === "duplicate_resume" && failure.extra.existing_resume_id) {
          setDuplicate(String(failure.extra.existing_resume_id));
        }
        setError(failure.message);
        return;
      }
      const created = body as ResumeDetail;
      router.push(`/profile/resume/${created.id}`);
      router.refresh();
    } catch {
      setError("The upload failed. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={(e) => void submit(e)} aria-label="Import a resume">
      <div className="field">
        <label htmlFor="resume-file">Resume file (PDF or DOCX, up to 2 MB)</label>
        <input
          id="resume-file"
          name="file"
          type="file"
          accept={`.pdf,.docx,application/pdf,${DOCX}`}
          required
        />
      </div>
      <p className="small muted">
        The file is read on SCREED’s server and then discarded. It is not sent to any AI service or
        third party. Nothing is added to your profile until you review it.
      </p>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}{" "}
          {duplicate ? (
            <Link href={`/profile/resume/${duplicate}`}>Open the earlier import</Link>
          ) : null}
        </p>
      ) : null}
      <div className="row">
        <button className="button" type="submit" disabled={busy}>
          {busy ? "Reading…" : "Import resume"}
        </button>
      </div>
    </form>
  );
}
