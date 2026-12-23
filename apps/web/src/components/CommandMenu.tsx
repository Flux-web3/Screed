"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AREAS } from "@/lib/account-nav";
import type { ApplicationPage } from "@/lib/api/types";
import { statusLabel } from "@/lib/applications";
import { api } from "@/lib/client";

import { Icon, type IconName } from "./Icon";

const OPEN = "screed:command";

type Entry = { group: string; label: string; note: string; href: string; icon: IconName };

const PAGES: Entry[] = AREAS.flatMap((area) =>
  (area.sections.length ? area.sections : [area]).map((page) => ({
    group: "Go to",
    label: page.label,
    note: page.label === area.label ? "" : area.label,
    href: page.href,
    icon: area.key,
  })),
);

const ACTIONS: Entry[] = [
  ["Add an application", "/applications/new", "applications"],
  ["Write a STAR answer", "/prep/answers/new", "prep"],
  ["Import a resume", "/profile/resume", "profile"],
  ["Continue setup", "/onboarding", "home"],
].map(([label, href, icon]) => ({
  group: "Do",
  label: label!,
  note: "",
  href: href!,
  icon: icon as IconName,
}));

export function CommandButton({
  className,
  children,
}: {
  className: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      className={className}
      aria-haspopup="dialog"
      onClick={() => window.dispatchEvent(new Event(OPEN))}
    >
      {children}
    </button>
  );
}

/** Jump to a page, one of your applications, or a job search, by typing. Ctrl K or Cmd K. */
export function CommandMenu() {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [index, setIndex] = useState(0);
  const [found, setFound] = useState<{ q: string; entries: Entry[] }>({ q: "", entries: [] });

  useEffect(() => {
    const open = () => {
      if (dialog.current?.open) return;
      setText("");
      setIndex(0);
      dialog.current?.showModal();
    };
    const key = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        open();
      }
    };
    window.addEventListener(OPEN, open);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener(OPEN, open);
      window.removeEventListener("keydown", key);
    };
  }, []);

  const q = text.trim();
  useEffect(() => {
    if (q.length < 2) return;
    let stale = false;
    const timer = setTimeout(async () => {
      const page = await api<ApplicationPage>(
        `me/applications?${new URLSearchParams({ q, limit: "5" })}`,
      ).catch(() => null);
      if (stale || !page) return;
      setFound({
        q,
        entries: page.items.map((app) => ({
          group: "Your applications",
          label: `${app.job_title}, ${app.company_name}`,
          note: statusLabel(app.status),
          href: `/applications/${app.id}`,
          icon: "applications",
        })),
      });
    }, 200);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [q]);

  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (entry: Entry) => {
    const name = `${entry.label} ${entry.note}`.toLowerCase();
    return words.every((word) => name.includes(word));
  };
  const entries: Entry[] = [
    ...(q.length >= 2 && found.q === q ? found.entries : []),
    ...(q
      ? [
          {
            group: "Search",
            label: `Search jobs for “${q}”`,
            note: "",
            href: `/jobs?${new URLSearchParams({ q })}`,
            icon: "discover" as const,
          },
        ]
      : []),
    ...ACTIONS.filter(matches),
    ...PAGES.filter(matches),
  ];
  const current = Math.min(index, entries.length - 1);

  const choose = (entry: Entry | undefined) => {
    if (!entry) return;
    dialog.current?.close();
    router.push(entry.href);
  };
  const point = (next: number) => {
    setIndex(next);
    list.current?.querySelector(`#command-${next}`)?.scrollIntoView({ block: "nearest" });
  };

  return (
    <dialog
      ref={dialog}
      className="command"
      aria-label="Search SCREED"
      onClick={(event) => {
        if (event.target === dialog.current) dialog.current?.close();
      }}
    >
      <div className="command__box">
        <div className="command__field">
          <Icon name="search" />
          <input
            type="text"
            role="combobox"
            aria-label="Search pages, applications and jobs"
            aria-expanded="true"
            aria-controls="command-list"
            aria-activedescendant={entries.length ? `command-${current}` : undefined}
            autoComplete="off"
            placeholder="Search pages, applications and jobs"
            maxLength={100}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setIndex(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") point((current + 1) % entries.length);
              else if (event.key === "ArrowUp")
                point((current - 1 + entries.length) % entries.length);
              else if (event.key === "Enter") choose(entries[current]);
              else return;
              event.preventDefault();
            }}
          />
          <button
            type="button"
            className="button button--ghost button--small"
            onClick={() => dialog.current?.close()}
          >
            Close
          </button>
        </div>
        <div
          className="command__list"
          id="command-list"
          role="listbox"
          aria-label="Results"
          ref={list}
        >
          {entries.map((entry, i) => (
            <div key={`${entry.group}-${entry.href}`} role="presentation">
              {entry.group !== entries[i - 1]?.group ? (
                <p className="command__group" role="presentation">
                  {entry.group}
                </p>
              ) : null}
              <div
                id={`command-${i}`}
                role="option"
                aria-selected={i === current}
                className="command__item"
                onPointerMove={() => i !== index && setIndex(i)}
                onClick={() => choose(entry)}
              >
                <Icon name={entry.icon} />
                <span>{entry.label}</span>
                {entry.note ? <span>{entry.note}</span> : null}
              </div>
            </div>
          ))}
        </div>
      </div>
    </dialog>
  );
}
