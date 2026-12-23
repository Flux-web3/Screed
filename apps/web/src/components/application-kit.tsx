"use client";
/** What the parts of an application's page share: sending a change, and reading a form. */
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";

import { api, errorMessage } from "@/lib/client";

export type Send = (path: string, method: string, body?: unknown) => Promise<boolean>;

export function useSend(id: string): [Send, boolean, string | null, string | null] {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const send: Send = async (path, method, body) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      await api(`me/applications/${id}${path}`, { method, body });
      setDone("Saved.");
      router.refresh();
      return true;
    } catch (caught) {
      setError(errorMessage(caught));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return [send, busy, error, done];
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function formValues(form: HTMLFormElement): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  new FormData(form).forEach((value, key) => {
    const v = String(value).trim();
    out[key] = v === "" ? null : v;
  });
  return out;
}
