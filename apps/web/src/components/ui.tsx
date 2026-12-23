/** Shared building blocks. No state: usable from server and client components. */
import Link from "next/link";
import type { ReactNode } from "react";

import { statusLabel } from "@/lib/applications";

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
}: {
  title: ReactNode;
  id: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section
      className={`panel ${flush ? "panel--flush" : ""} ${className}`.trim()}
      aria-labelledby={id}
    >
      <div className="section-head">
        <h2 id={id}>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

// One lap of the hexagon, clockwise from the top, measured as 100 units.
const HEX = "M50 6 94 31v50L50 106 6 81V31z";

/**
 * SCREED's measure. The outline fills in proportion to `value`. Only pass
 * numbers the API returned or counts of the user's own records.
 */
export function HexProgress({
  value,
  max = 100,
  label,
  size = 72,
  children,
}: {
  value: number;
  max?: number;
  label: string;
  size?: number;
  children?: ReactNode;
}) {
  const share = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0;
  const gradient = `hex-${label.replace(/\W+/g, "-")}-${size}`;
  return (
    <span
      className="hex"
      style={{ "--size": `${size}px` } as React.CSSProperties}
      role="img"
      aria-label={label}
    >
      <svg viewBox="0 0 100 112" fill="none" aria-hidden="true">
        <defs>
          <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="var(--signal)" />
            <stop offset="0.55" stopColor="#3A6BFF" />
            <stop offset="1" stopColor="#8B3DFF" />
          </linearGradient>
        </defs>
        <path className="hex__track" d={HEX} strokeWidth="7" strokeLinejoin="round" />
        {share > 0 ? (
          <path
            className="hex__fill"
            d={HEX}
            pathLength={100}
            stroke={`url(#${gradient})`}
            strokeWidth="7"
            strokeLinejoin="round"
            strokeLinecap="round"
            style={{ strokeDashoffset: 100 - share * 100 }}
          />
        ) : null}
      </svg>
      <span className="hex__value" aria-hidden="true">
        {children ?? value}
      </span>
    </span>
  );
}

export function Meter({
  value,
  max,
  label,
  text,
  hideLabel = false,
}: {
  value: number;
  max: number;
  label: string;
  /** The value in words, e.g. "3 of 5 tasks done". */
  text: string;
  hideLabel?: boolean;
}) {
  const share = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0;
  return (
    <div className="meter">
      {hideLabel ? null : (
        <div className="meter__label">
          <span>{label}</span>
          <span className="muted num">{text}</span>
        </div>
      )}
      <div
        className="meter__bar"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={Math.min(value, max)}
        aria-valuetext={text}
      >
        <span style={{ width: `${share * 100}%` }} />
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

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", timeZone: "UTC" });
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });

/** A small calendar leaf. The full date is always written next to it. */
export function DateLeaf({ iso }: { iso: string }) {
  const date = new Date(iso);
  return (
    <div className="when" aria-hidden="true">
      <b>{DAY.format(date)}</b>
      {MONTH.format(date)}
    </div>
  );
}
