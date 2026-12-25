"use client";

import { Fragment, useState, type FormEvent } from "react";

import type { ApplicationDetail } from "@/lib/api/types";
import {
  EMPLOYMENT_LABELS,
  PERIOD_LABELS,
  WORK_MODE_LABELS,
  originLabel,
  type Origin,
} from "@/lib/applications";

import { Section, formValues, type Send } from "./application-kit";
import { VacancyFields, amount, vacancyBody, type Proposals } from "./VacancyFields";
import { When } from "./When";

const METHODS: Record<string, string> = {
  url: "from a link",
  text: "from text you gave",
  file: "from a file you gave",
  image: "from a picture you gave",
  manual: "by you",
};

/** The vacancy as saved with this application. It stays when the listing disappears. */
export function ApplicationVacancy({
  app,
  send,
  busy,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const saved = app.vacancy;
  const suggestions = (saved?.suggestions ?? {}) as Proposals;
  const waiting = Object.keys(suggestions).length;
  const where = (saved?.provenance ?? {}) as Record<string, Origin>;
  const pay = saved
    ? saved.salary_text ||
      [saved.salary_min, saved.salary_max]
        .filter((v) => v !== null)
        .map(amount)
        .join(" to ") +
        ` ${saved.salary_currency ?? ""} ${saved.salary_period ? PERIOD_LABELS[saved.salary_period] : ""}`
    : "";
  const facts = saved
    ? (
        [
          ["work_mode", "Where you work", saved.work_mode && WORK_MODE_LABELS[saved.work_mode]],
          [
            "employment_type",
            "Employment",
            saved.employment_type && EMPLOYMENT_LABELS[saved.employment_type],
          ],
          [saved.salary_text ? "salary_text" : "salary_min", "Pay", pay.trim()],
        ] as const
      ).filter(([, , value]) => value)
    : [];
  const lists = saved
    ? (
        [
          ["requirements", "What they ask for", saved.requirements],
          ["preferred", "Nice to have", saved.preferred],
          ["responsibilities", "What you would do", saved.responsibilities],
          ["skills", "Skills", saved.skills],
        ] as const
      ).filter(([, , items]) => items.length)
    : [];
  const values = {
    ...Object.fromEntries(Object.entries(suggestions).map(([k, p]) => [k, p.value])),
    ...Object.fromEntries(
      Object.entries(saved ?? {}).filter(
        ([k, v]) => !(k in suggestions) && v !== null && !(Array.isArray(v) && !v.length),
      ),
    ),
  };
  return (
    <Section title="The vacancy" id="vacancy">
      {saved ? (
        <p className="small muted">
          Saved {METHODS[saved.method]}, last changed <When mid iso={saved.updated_at} />. Only you
          can see it, and it stays here when the listing is gone.
        </p>
      ) : (
        <p className="small muted">
          Keep the text and the requirements here, so you still have them when the listing is gone.
        </p>
      )}
      {waiting ? (
        <p className="notice notice--warning">
          {waiting} {waiting === 1 ? "detail was" : "details were"} read from the text and not
          checked by you yet. Open the form below to check and save them.
        </p>
      ) : null}
      {facts.length ? (
        <dl className="deflist">
          {facts.map(([name, label, value]) => (
            <Fragment key={name}>
              <dt>{label}</dt>
              <dd>
                {value} <span className="small muted">({originLabel(where[name])})</span>
              </dd>
            </Fragment>
          ))}
        </dl>
      ) : null}
      {lists.map(([name, label, items]) => (
        <div key={name}>
          <h3>
            {label} <span className="small muted">({originLabel(where[name])})</span>
          </h3>
          <ul>
            {items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ))}
      {saved?.description ? (
        <details>
          <summary>Text of the vacancy</summary>
          <p className="description small">{saved.description}</p>
        </details>
      ) : null}
      <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          {waiting ? "Check and save" : saved ? "Edit the vacancy" : "Add the vacancy"}
        </summary>
        {open ? (
          <form
            className="form"
            aria-label="Edit the vacancy"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const body = vacancyBody(formValues(e.currentTarget));
              if (await send("/vacancy", "PATCH", body)) setOpen(false);
            }}
          >
            <VacancyFields id="w" values={values} proposals={suggestions} />
            <button className="button button--small" type="submit" disabled={busy}>
              Save vacancy
            </button>
          </form>
        ) : null}
      </details>
    </Section>
  );
}
