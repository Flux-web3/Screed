"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { jobQuery, pageHref, type RawParams } from "@/lib/search";
import { splitRoles } from "@/lib/search-terms";

/** The filters a form would send, in the form of a page address. */
function address(form: FormData): string {
  const raw: RawParams = {};
  for (const key of new Set(form.keys())) raw[key] = form.getAll(key).map(String);
  // The box is the last field with its name; the roles before it are in the search already.
  const roles = form.getAll("q").map(String);
  raw.q = [...roles.slice(0, -1), ...splitRoles(roles.at(-1) ?? "")];
  return pageHref("/jobs", jobQuery(raw), null);
}

/**
 * The job search: a plain GET form that works without this script. The script splits
 * "nurse, driver", keeps the address short, and leaves the page alone when nothing changed.
 */
export function SearchForm({ current, children }: { current: string; children: ReactNode }) {
  const ref = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const form = ref.current;
    if (!form) return;
    const fill = ({ formData }: FormDataEvent) => {
      const query = new URL(address(formData), window.location.href).searchParams;
      for (const key of [...formData.keys()]) formData.delete(key);
      for (const [key, value] of query) formData.append(key, value);
    };
    form.addEventListener("formdata", fill);
    return () => form.removeEventListener("formdata", fill);
  }, []);
  return (
    <form
      ref={ref}
      method="get"
      action="/jobs"
      role="search"
      aria-label="Job search"
      className="search"
      onSubmit={(event) => {
        const form = event.currentTarget;
        const next = new URLSearchParams([...new FormData(form)].map(([k, v]) => [k, String(v)]));
        const now = new URLSearchParams(current);
        next.sort();
        now.sort();
        if (next.toString() !== now.toString()) return;
        // Nothing new: the boxes are empty, or hold what is in the search already.
        event.preventDefault();
        for (const box of form.querySelectorAll<HTMLInputElement>("[data-term]"))
          box.value = box.defaultValue;
      }}
    >
      {children}
    </form>
  );
}
