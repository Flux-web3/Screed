"use client";

import type { ReactNode } from "react";

import {
  EMPLOYMENT_LABELS,
  PERIOD_LABELS,
  WORK_MODE_LABELS,
  certainty,
  lines,
  type Proposal,
} from "@/lib/applications";

export type Proposals = Record<string, Proposal>;

/** Money without the decimals nobody wrote. */
export const amount = (value: unknown) => String(value ?? "").replace(/\.0+$/, "");

/** What the reading found for this field, and how sure it is. */
export function ReadHint({ id, proposal }: { id: string; proposal?: Proposal }) {
  if (!proposal) return null;
  const { label, sure } = certainty(proposal.confidence);
  return (
    <span className="hint" id={id}>
      <span className={sure ? undefined : "due"}>{label}</span>
      {proposal.excerpt ? `: “${proposal.excerpt}”` : ""}
    </span>
  );
}

/** A field of a form filled in from a reading. */
export function ReadField({
  id,
  name,
  label,
  proposal,
  children,
}: {
  id: string;
  name: string;
  label: string;
  proposal?: Proposal;
  /** Gets the attributes that tie the control to its label and hint. */
  children: (props: { id: string; name: string; "aria-describedby"?: string }) => ReactNode;
}) {
  const hint = `${id}-${name}-hint`;
  return (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      {children({
        id: `${id}-${name}`,
        name,
        "aria-describedby": proposal ? hint : undefined,
      })}
      <ReadHint id={hint} proposal={proposal} />
    </div>
  );
}

const LISTS = [
  ["requirements", "What they ask for"],
  ["preferred", "Nice to have"],
  ["responsibilities", "What you would do"],
  ["skills", "Skills"],
] as const;

export type VacancyValues = Partial<Record<string, unknown>>;

/** The vacancy itself: pay, terms, what it asks for, and its text. */
export function VacancyFields({
  id,
  values,
  proposals = {},
}: {
  id: string;
  values: VacancyValues;
  proposals?: Proposals;
}) {
  const text = (name: string) => String(values[name] ?? "");
  const choice = (name: string, label: string, options: Record<string, string>) => (
    <ReadField id={id} name={name} label={label} proposal={proposals[name]}>
      {(props) => (
        <select {...props} defaultValue={text(name)}>
          <option value="">Not known</option>
          {Object.entries(options).map(([value, words]) => (
            <option key={value} value={value}>
              {words}
            </option>
          ))}
        </select>
      )}
    </ReadField>
  );
  return (
    <>
      <div className="grid-2">
        {choice("work_mode", "Where you work", WORK_MODE_LABELS)}
        {choice("employment_type", "Employment", EMPLOYMENT_LABELS)}
        <ReadField
          id={id}
          name="salary_text"
          label="Pay, as written"
          proposal={proposals.salary_text}
        >
          {(props) => <input {...props} maxLength={200} defaultValue={text("salary_text")} />}
        </ReadField>
        {choice("salary_period", "Pay period", PERIOD_LABELS)}
        {(["salary_min", "salary_max"] as const).map((name) => (
          <ReadField
            key={name}
            id={id}
            name={name}
            label={name === "salary_min" ? "Lowest pay" : "Highest pay"}
            proposal={proposals[name]}
          >
            {(props) => (
              <input
                {...props}
                type="number"
                min={0}
                step="any"
                inputMode="decimal"
                defaultValue={amount(values[name])}
              />
            )}
          </ReadField>
        ))}
        <ReadField
          id={id}
          name="salary_currency"
          label="Currency"
          proposal={proposals.salary_currency}
        >
          {(props) => (
            <input
              {...props}
              maxLength={3}
              pattern="[A-Za-z]{3}"
              title="Three letters, such as NGN or EUR"
              placeholder="e.g. NGN"
              defaultValue={text("salary_currency")}
            />
          )}
        </ReadField>
      </div>
      {LISTS.map(([name, label]) => (
        <ReadField
          key={name}
          id={id}
          name={name}
          label={`${label} (one per line)`}
          proposal={
            proposals[name] && { ...proposals[name], excerpt: undefined /* shown in the field */ }
          }
        >
          {(props) => (
            <textarea
              {...props}
              rows={Math.min(8, Math.max(2, ((values[name] as string[]) ?? []).length))}
              defaultValue={((values[name] as string[]) ?? []).join("\n")}
            />
          )}
        </ReadField>
      ))}
      <div className="field">
        <label htmlFor={`${id}-description`}>Text of the vacancy</label>
        <textarea
          id={`${id}-description`}
          name="description"
          rows={6}
          maxLength={60000}
          defaultValue={text("description")}
        />
      </div>
    </>
  );
}

/** The fields above as the API takes them. */
export function vacancyBody(v: Record<string, string | null>) {
  return {
    description: v.description,
    work_mode: v.work_mode,
    employment_type: v.employment_type,
    salary_text: v.salary_text,
    salary_min: v.salary_min,
    salary_max: v.salary_max,
    salary_currency: v.salary_currency?.toUpperCase() ?? null,
    salary_period: v.salary_period,
    ...Object.fromEntries(LISTS.map(([name]) => [name, lines(v[name])])),
  };
}
