"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

import type { CalendarItem } from "@/lib/api/types";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import {
  CALENDAR_LABELS,
  byDay,
  isMonth,
  monthOf,
  shiftMonth,
  span,
  today,
  weeks,
} from "@/lib/calendar";
import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const never = () => () => {};

const monthName = (month: string) =>
  new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${month}-01T00:00:00Z`),
  );
const clock = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" }).format(new Date(iso));

function Entry({ item }: { item: CalendarItem }) {
  const href = item.application_id
    ? `/applications/${item.application_id}`
    : `/jobs/${item.job_id}`;
  const detail =
    item.kind === "interview" && item.detail
      ? (INTERVIEW_KIND_LABELS[item.detail] ?? item.detail).toLowerCase()
      : null;
  return (
    <li className="cal-entry" data-kind={item.kind} data-done={item.done || undefined}>
      <span className="cal-entry__time num">{item.at ? clock(item.at) : "All day"}</span>
      <div>
        <Link className="item__title" href={href}>
          {CALENDAR_LABELS[item.kind]}: {item.company_name}
        </Link>
        <p className="small muted">
          {[
            item.job_title,
            detail,
            item.duration_minutes && `${item.duration_minutes} minutes`,
            item.done && "done",
          ]
            .filter(Boolean)
            .join(", ")}
        </p>
        {item.note ? <p className="small description">{item.note}</p> : null}
      </div>
    </li>
  );
}

/**
 * A month of interviews, assessments, follow-ups, reminders and closing dates. Which day
 * a moment falls on depends on the reader's time zone, which only the browser knows, so
 * the month is fetched here and not on the server.
 */
export function CalendarView() {
  const inBrowser = useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
  if (!inBrowser) return <p className="muted">Loading your calendar…</p>;
  return <Month />;
}

function Month() {
  const router = useRouter();
  const path = usePathname();
  const wanted = useSearchParams().get("month");
  const month = isMonth(wanted) ? wanted : monthOf(new Date());
  const [loaded, setLoaded] = useState<{ month: string; items: CalendarItem[] } | null>(null);
  const [failed, setFailed] = useState<{ month: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    const query = new URLSearchParams(span(month));
    api<{ items: CalendarItem[] }>(`me/applications/calendar?${query.toString()}`)
      .then((page) => current && setLoaded({ month, items: page.items }))
      .catch((caught) => current && setFailed({ month, message: errorMessage(caught) }));
    return () => {
      current = false;
    };
  }, [month, attempt]);

  const items = loaded?.month === month ? loaded.items : null;
  const error = failed?.month === month && !items ? failed.message : null;
  // The API works in UTC days, so a plain date just outside the month can come along.
  const days = byDay(items ?? []).filter(([day]) => day.startsWith(month));
  const onDay = new Map(days);
  const now = today();
  const go = (next: string) =>
    router.replace(next === monthOf(new Date()) ? path : `${path}?month=${next}`, {
      scroll: false,
    });

  return (
    <div className="cal">
      <section className="panel cal__month" aria-labelledby="cal-title">
        <div className="section-head">
          <h2 id="cal-title" aria-live="polite">
            {monthName(month)}
          </h2>
          <div className="row">
            <button
              type="button"
              className="button button--small button--secondary"
              onClick={() => go(shiftMonth(month, -1))}
            >
              Previous<span className="visually-hidden"> month</span>
            </button>
            {month === now.slice(0, 7) ? null : (
              <button
                type="button"
                className="button button--small button--secondary"
                onClick={() => go(now.slice(0, 7))}
              >
                This month
              </button>
            )}
            <button
              type="button"
              className="button button--small button--secondary"
              onClick={() => go(shiftMonth(month, 1))}
            >
              Next<span className="visually-hidden"> month</span>
            </button>
          </div>
        </div>
        <table className="cal-grid">
          <caption className="visually-hidden">
            {monthName(month)}. Days with entries link to them.
          </caption>
          <thead>
            <tr>
              {WEEKDAYS.map((day) => (
                <th key={day} scope="col">
                  <abbr title={day}>{day.slice(0, 2)}</abbr>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {weeks(month).map((week) => (
              <tr key={week[0]}>
                {week.map((day) => {
                  const list = onDay.get(day);
                  const number = Number(day.slice(8));
                  if (!day.startsWith(month)) return <td key={day} />;
                  return (
                    <td key={day} aria-current={day === now ? "date" : undefined}>
                      {list ? (
                        <a
                          href={`#day-${day}`}
                          aria-label={`${formatDate(day)}, ${list.length} ${list.length === 1 ? "entry" : "entries"}`}
                        >
                          {number}
                          <span className="cal-dots" aria-hidden="true">
                            {list.slice(0, 3).map((item, i) => (
                              <i key={i} data-kind={item.kind} />
                            ))}
                          </span>
                        </a>
                      ) : (
                        <span>{number}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small muted">
          Times are in your time zone, {Intl.DateTimeFormat().resolvedOptions().timeZone}.
        </p>
      </section>
      <section className="panel" aria-label="Entries this month" aria-busy={!items && !error}>
        {error ? (
          <div className="notice notice--error" role="alert">
            <p>{error}</p>
            <button
              type="button"
              className="button button--small button--secondary"
              onClick={() => {
                setFailed(null);
                setAttempt(attempt + 1);
              }}
            >
              Try again
            </button>
          </div>
        ) : !items ? (
          <p className="muted">Loading…</p>
        ) : days.length === 0 ? (
          <p className="muted">
            Nothing in {monthName(month)}. Interviews, assessments, follow-ups and closing dates
            that you add to an application appear here.
          </p>
        ) : (
          days.map(([day, list]) => (
            <div key={day} id={`day-${day}`} className="cal-day">
              <h3>
                {new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" }).format(
                  new Date(`${day}T00:00:00Z`),
                )}
                , {formatDate(day)}
                {day === now ? " (today)" : ""}
              </h3>
              <ul className="rows">
                {list.map((item, i) => (
                  <Entry key={i} item={item} />
                ))}
              </ul>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
