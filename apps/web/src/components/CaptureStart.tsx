"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { errorFromBody } from "@/lib/api/errors";
import type { CaptureOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { MAX_PICTURE, PICTURE_TYPES, readPicture } from "@/lib/ocr";

import { formValues } from "./application-kit";

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const MAX_TEXT = 60_000;

async function uploadDocument(file: File, url: string | null): Promise<CaptureOut> {
  const response = await fetch("/api/capture", {
    method: "POST",
    headers: {
      "Content-Type": file.name.toLowerCase().endsWith(".pdf") ? "application/pdf" : DOCX,
      "X-Screed-CSRF": "1",
      // A header holds plain characters only; the API checks the address itself.
      ...(url ? { "X-Source-Url": encodeURI(decodeURI(url)) } : {}),
    },
    body: file,
    credentials: "same-origin",
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw errorFromBody(response.status, body);
  return body as CaptureOut;
}

/** Give SCREED a vacancy from elsewhere: a link, its text, a file or a screenshot. */
export function CaptureStart() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(form: HTMLFormElement) {
    const { url = null, text = null } = formValues(form);
    const file = (form.elements.namedItem("file") as HTMLInputElement).files?.[0];
    setError(null);
    if (!url && !text && !file)
      return setError("Give the link, the text or a file of the vacancy.");
    if (text && file) return setError("Use the text or a file, not both.");
    const picture = file && PICTURE_TYPES.includes(file.type);
    if (file && !picture) {
      if (!/\.(pdf|docx)$/i.test(file.name))
        return setError("Use a PDF, a Word (.docx) file, or a PNG, JPEG or WebP picture.");
      if (file.size > 2 * 1024 * 1024) return setError("The file is larger than 2 MB.");
    }
    if (picture && file.size > MAX_PICTURE) return setError("The picture is larger than 10 MB.");
    setBusy("Reading…");
    try {
      let capture: CaptureOut;
      if (picture) {
        const found = await readPicture(file, (n) => setBusy(`Reading the picture, ${n}%`)).catch(
          () => null,
        );
        if (found === null) {
          setError(
            "This device could not read the picture. Paste the text of the vacancy instead.",
          );
          return;
        }
        if (found.length < 20) {
          setError(
            "No text could be read in this picture. Try a sharper screenshot, or paste the text.",
          );
          return;
        }
        capture = await api<CaptureOut>("me/captures", {
          method: "POST",
          body: { url, text: found.slice(0, MAX_TEXT), method: "image" },
        });
      } else if (file) {
        capture = await uploadDocument(file, url);
      } else {
        capture = await api<CaptureOut>("me/captures", { method: "POST", body: { url, text } });
      }
      router.push(`/applications/capture/${capture.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  return (
    <form
      className="form"
      aria-label="Read a vacancy"
      noValidate
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        void submit(e.currentTarget);
      }}
    >
      <div className="field">
        <label htmlFor="c-url">Link to the vacancy</label>
        <input
          id="c-url"
          name="url"
          type="url"
          inputMode="url"
          maxLength={2048}
          placeholder="https://"
          aria-describedby="c-url-hint"
        />
        <span className="hint" id="c-url-hint">
          SCREED keeps the link and checks whether it already lists the job. It does not open the
          page, so add the text or a file to have the details filled in.
        </span>
      </div>
      <div className="field">
        <label htmlFor="c-text">Text of the vacancy</label>
        <textarea id="c-text" name="text" rows={6} maxLength={MAX_TEXT} />
      </div>
      <div className="field">
        <label htmlFor="c-file">Or a file or screenshot</label>
        <input
          id="c-file"
          name="file"
          type="file"
          accept={`.pdf,.docx,application/pdf,${DOCX},${PICTURE_TYPES.join(",")}`}
          aria-describedby="c-file-hint"
        />
        <span className="hint" id="c-file-hint">
          PDF or Word up to 2 MB: read on SCREED’s server, then discarded. Pictures up to 10 MB in
          English: read on this device and never uploaded.
        </span>
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      <span className="row">
        <button className="button" type="submit" disabled={busy !== null}>
          {busy ?? "Read the vacancy"}
        </button>
        <span className="small muted">You check the details before anything is saved.</span>
      </span>
      <span className="visually-hidden" role="status">
        {busy ? "Reading the vacancy" : ""}
      </span>
    </form>
  );
}

/** Vacancies that were read but not saved yet. */
export function CaptureDrafts({ drafts }: { drafts: CaptureOut[] }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!drafts.length) return null;
  return (
    <section className="panel" aria-labelledby="drafts-title">
      <h2 id="drafts-title">Waiting for your review</h2>
      <p className="small muted">These are not applications yet. They are deleted after a week.</p>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      <ul className="rows">
        {drafts.map((draft) => {
          const title = draft.proposals.job_title?.value as string | undefined;
          const company = draft.proposals.company_name?.value as string | undefined;
          const name = [title, company].filter(Boolean).join(", ") || draft.source_url || "Vacancy";
          return (
            <li key={draft.id} className="item">
              <Link className="item__title item__main" href={`/applications/capture/${draft.id}`}>
                {name}
              </Link>
              <button
                type="button"
                className="button button--small button--secondary"
                aria-label={`Discard ${name}`}
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  setError(null);
                  try {
                    await api(`me/captures/${draft.id}`, { method: "DELETE" });
                    router.refresh();
                  } catch (caught) {
                    setError(errorMessage(caught));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Discard
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
