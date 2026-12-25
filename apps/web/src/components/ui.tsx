/** Shared building blocks. No state: usable from server and client components. */
import Link from "next/link";
import { useId, type ReactNode } from "react";

import { statusLabel } from "@/lib/applications";

import { Fold } from "./Fold";

export function PageHead({
  title,
  lede,
  crumbs,
  actions,
  children,
}: {
  title: ReactNode;
  lede?: ReactNode;
  crumbs?: { href: string; label: string }[];
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div className="page-head__text">
        {crumbs?.length ? (
          <p className="crumbs">
            {crumbs.map((crumb, index) => (
              <span key={crumb.href}>
                {index ? <span aria-hidden="true"> / </span> : null}
                <Link href={crumb.href}>{crumb.label}</Link>
              </span>
            ))}
          </p>
        ) : null}
        <h1>{title}</h1>
        {lede ? <p className="page-head__lede">{lede}</p> : null}
        {children}
      </div>
      {actions ? <div className="row">{actions}</div> : null}
    </div>
  );
}

/** A titled region. `label` names it for assistive technology when it differs. */
export function Panel({
  title,
  id,
  action,
  children,
  className = "",
  flush = false,
  fold = false,
}: {
  title: ReactNode;
  id: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
  /** Closed under its heading on a phone; `fold` may be a short fact to show there. */
  fold?: boolean | string;
}) {
  return (
    <section
      className={`panel ${flush ? "panel--flush" : ""} ${className}`.trim()}
      aria-labelledby={id}
    >
      {fold ? (
        <Fold id={id} title={title} action={action} hint={fold === true ? undefined : fold}>
          {children}
        </Fold>
      ) : (
        <>
          <div className="section-head">
            <h2 id={id}>{title}</h2>
            {action}
          </div>
          {children}
        </>
      )}
    </section>
  );
}

const MOST_SEGMENTS = 60;

/**
 * SCREED's progress: a slanted channel in which each segment is one real thing
 * (a step, a task, a skill). Only pass counts of the user's own records, or
 * numbers the API returned.
 */
export function Track({ value, max, half = 0 }: { value: number; max: number; half?: number }) {
  const segments = Math.min(MOST_SEGMENTS, Math.max(1, max));
  const scale = max > 0 ? segments / max : 0;
  const on = Math.round(Math.min(value, max) * scale);
  const part = on + Math.round(Math.min(half, Math.max(0, max - value)) * scale);
  return (
    <div
      className="track"
      data-dense={segments > 24}
      style={{ "--n": segments } as React.CSSProperties}
    >
      {Array.from({ length: segments }, (_, i) => (
        <i
          key={i}
          style={{ "--i": i } as React.CSSProperties}
          data-on={i < on ? "full" : i < part ? "half" : undefined}
        />
      ))}
    </div>
  );
}

/** A named, counted progress channel. */
export function Meter({
  value,
  max,
  half,
  label,
  text,
  hideLabel = false,
}: {
  value: number;
  max: number;
  /** Counted but not settled, e.g. skills read from a resume and not confirmed. */
  half?: number;
  label: string;
  /** The value in words, e.g. "3 of 5 tasks done". */
  text: string;
  hideLabel?: boolean;
}) {
  return (
    <div className="meter">
      {hideLabel ? null : (
        <div className="meter__label">
          <span>{label}</span>
          <span className="muted num">{text}</span>
        </div>
      )}
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={Math.min(value, max)}
        aria-valuetext={text}
      >
        <Track value={value} max={max} half={half} />
      </div>
    </div>
  );
}

export function Tick({ status, children }: { status: string; children?: ReactNode }) {
  return (
    <span className="tick" data-status={status} aria-hidden="true">
      {children ?? (status === "done" ? "✓" : "")}
    </span>
  );
}

/** An application's stage: a coloured marker plus its name, never colour alone. */
export function Stage({ status }: { status: string }) {
  return (
    <span className="stage" data-stage={status}>
      {statusLabel(status)}
    </span>
  );
}

const HEXAGON = "M20 2.5 36 11.75v18.5L20 39.5 4 30.25v-18.5z";

/** A real score out of 100 drawn on the hexagon, with what it means beside it. */
export function Score({
  value,
  label,
  text,
  tone,
  large = false,
}: {
  value: number;
  /** What is scored, for screen readers. */
  label: string;
  text: string | null;
  tone?: string | null;
  large?: boolean;
}) {
  const id = useId();
  return (
    <span className={`score ${large ? "score--large" : ""}`} data-tone={tone ?? undefined}>
      <span className="score__hex" role="img" aria-label={`${label} ${value} out of 100`}>
        <svg viewBox="0 0 40 42" fill="none" strokeWidth={large ? 3 : 3.4} aria-hidden="true">
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stopColor="var(--stage-applied)" />
              <stop offset="0.5" stopColor="var(--accent)" />
              <stop offset="1" stopColor="var(--stage-offer)" />
            </linearGradient>
          </defs>
          <path d={HEXAGON} stroke="var(--track)" />
          <path
            className="score__fill"
            d={HEXAGON}
            pathLength={100}
            stroke={`url(#${id})`}
            strokeDasharray="100"
            strokeDashoffset={100 - Math.max(0, Math.min(100, value))}
          />
        </svg>
        <b>{value}</b>
      </span>
      {text}
    </span>
  );
}
