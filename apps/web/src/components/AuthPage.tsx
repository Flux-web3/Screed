import type { ReactNode } from "react";

import { BrandMark } from "./Brand";

const POINTS = [
  [
    "Matches that explain themselves",
    "See what fits, what does not, and what a listing leaves out.",
  ],
  [
    "One place for every application",
    "Stages, interviews, notes and follow-ups, on the web and in Telegram.",
  ],
  ["Your data stays yours", "Export everything or delete your account whenever you like."],
] as const;

/** Sign-in and account pages: the task on one side, what it opens on the other. */
export function AuthPage({
  title,
  lede,
  children,
}: {
  title: string;
  lede?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="auth-page">
      <aside className="auth-aside stage-navy" aria-label="What SCREED does">
        <BrandMark className="auth-aside__mark" />
        <ul className="promise promise--single">
          {POINTS.map(([heading, body]) => (
            <li key={heading}>
              <h2>{heading}</h2>
              <p>{body}</p>
            </li>
          ))}
        </ul>
      </aside>
      <section className="auth panel">
        <h1>{title}</h1>
        {lede ? <p className="auth__lead">{lede}</p> : null}
        {children}
      </section>
    </div>
  );
}
