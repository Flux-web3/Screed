/**
 * The product, shown on the landing page. These are SCREED's own components' styles
 * with made-up content: every one is captioned as an example, is `inert`, and never
 * imitates a real listing, employer or result.
 */
import type { ReactNode } from "react";

import { AREAS } from "@/lib/account-nav";

import { BrandMark } from "./Brand";
import { CareerHexagon } from "./CareerMap";
import { Icon } from "./Icon";
import { Score, Tick, Track } from "./ui";

const EDGE = "M220 40 350 115V265L220 340 90 265V115z";
const JOURNEY = [
  { x: 220, y: 40, label: "Profile", sub: "what you can do", tx: 220, ty: 82, anchor: "middle" },
  { x: 350, y: 115, label: "Discover", sub: "approved sources", tx: 326, ty: 119, anchor: "end" },
  { x: 350, y: 265, label: "Match", sub: "with reasons", tx: 326, ty: 244, anchor: "end" },
  { x: 220, y: 340, label: "Apply", sub: "and track it", tx: 220, ty: 294, anchor: "middle" },
  { x: 90, y: 265, label: "Prepare", sub: "for interviews", tx: 114, ty: 244, anchor: "start" },
  { x: 90, y: 115, label: "Follow up", sub: "on time", tx: 114, ty: 119, anchor: "start" },
] as const;

/** The career journey drawn on SCREED's own shape. */
export function JourneyHexagon() {
  return (
    <svg
      className="journey"
      viewBox="60 10 320 362"
      role="img"
      aria-label="The SCREED journey: build your profile, discover jobs, see why they match, apply and track, prepare for interviews, and follow up on time."
    >
      <defs>
        <linearGradient id="journey-edge" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#18E0FF" />
          <stop offset="0.5" stopColor="#3A6BFF" />
          <stop offset="1" stopColor="#8B3DFF" />
        </linearGradient>
      </defs>
      <path d={EDGE} fill="#0b1026" stroke="#1f2850" strokeWidth="3" />
      <path
        className="journey__edge"
        d={EDGE}
        pathLength={100}
        fill="none"
        stroke="url(#journey-edge)"
        strokeWidth="3"
      />
      {JOURNEY.map((stage) => (
        <g key={stage.label}>
          <path
            d={`M${stage.x} ${stage.y - 15}l13 7.5v15l-13 7.5-13-7.5v-15z`}
            fill="#050816"
            stroke="url(#journey-edge)"
            strokeWidth="2.5"
          />
          <text x={stage.tx} y={stage.ty} textAnchor={stage.anchor}>
            {stage.label}
          </text>
          <text className="journey__sub" x={stage.tx} y={stage.ty + 16} textAnchor={stage.anchor}>
            {stage.sub}
          </text>
        </g>
      ))}
      <svg x="194" y="160" width="52" height="60">
        <BrandMark className="" />
      </svg>
    </svg>
  );
}

function Example({
  caption,
  className = "",
  children,
}: {
  caption: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <figure className={`example ${className}`.trim()}>
      <div className="example__view" inert>
        {children}
      </div>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

const STAGES = [
  ["applied", "Applied", 4],
  ["assessment", "Assessment", 1],
  ["interview", "Interview", 2],
  ["offer", "Offer", 1],
] as const;

function Stages() {
  return (
    <ul className="stage-strip__open">
      {STAGES.map(([stage, name, count]) => (
        <li key={stage}>
          <span data-stage={stage}>
            <b className="num">{count}</b> {name}
          </span>
        </li>
      ))}
    </ul>
  );
}

function ExampleJob({
  initials,
  title,
  facts,
  score,
  meaning,
  why,
}: {
  initials: string;
  title: string;
  facts: string;
  score: number;
  meaning: "strong" | "partial";
  why?: string;
}) {
  return (
    <div className="job-card" data-compact="true">
      <span className="monogram">{initials}</span>
      <div className="job-card__body">
        <p className="job-card__title">
          <b>{title}</b>
        </p>
        <p className="small muted">{facts}</p>
        {why ? <p className="small job-card__why">{why}</p> : null}
      </div>
      <div className="job-card__aside">
        <Score
          label="Example match score"
          value={score}
          text={meaning === "strong" ? "Strong match" : "Partial match"}
          tone={meaning}
        />
      </div>
    </div>
  );
}

const MAP = [
  ["profile", "Profile", true],
  ["skills", "Skills", true],
  ["targets", "Job targets", true],
  ["documents", "Documents", true],
  ["applications", "Applications", true],
  ["prep", "Interview prep", false],
] as const;

/** The dashboard, as a signed-in person sees it. */
export function WorkspacePreview() {
  return (
    <Example
      className="preview"
      caption="The SCREED workspace, with example data. Not real jobs or employers."
    >
      <div className="preview__side">
        <span className="brand">
          <BrandMark />
          SCREED
        </span>
        {AREAS.map((area, i) => (
          <span key={area.key} data-current={i === 0}>
            <Icon name={area.key} />
            {area.label}
          </span>
        ))}
      </div>
      <div className="preview__sheet">
        <div className="next">
          <div className="next__lead">
            <div>
              <p className="small muted">Next step</p>
              <p className="next__title">Prepare for your interview at Example Studio</p>
              <p className="muted">Tomorrow, 14:30. 2 preparation tasks left.</p>
            </div>
            <span className="button">Continue preparing</span>
          </div>
        </div>
        <div className="preview__cols">
          <div className="stack">
            <p>
              <b>Applications</b>
            </p>
            <Stages />
            <p className="preview__gap">
              <b>Best matches</b>
            </p>
            <div className="job-list">
              <ExampleJob
                initials="ES"
                title="Product Designer"
                facts="Example Studio · Remote · Full-time"
                score={86}
                meaning="strong"
              />
              <ExampleJob
                initials="SC"
                title="UX Researcher"
                facts="Sample Company · Lagos · Hybrid"
                score={71}
                meaning="partial"
              />
            </div>
          </div>
          <div className="preview__map">
            <CareerHexagon areas={MAP.map(([key, , done]) => ({ key, done }))} />
            <ul className="list-plain small">
              {MAP.map(([key, name, done]) => (
                <li key={key} className="with-tick">
                  <Tick status={done ? "done" : "missing"} />
                  {name}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </Example>
  );
}

export function MatchDemo() {
  const rows = [
    ["done", "✓", "Your target title appears in the job title"],
    ["done", "✓", "Remote, as you asked"],
    ["missing", "–", "Asks for a skill that is not in your profile"],
    ["missing", "?", "Salary: the listing does not say"],
  ] as const;
  return (
    <Example caption="Example of a match explanation. Not a real listing.">
      <ExampleJob
        initials="ES"
        title="Product Designer"
        facts="Example Studio · Remote · Full-time"
        score={86}
        meaning="strong"
      />
      <ul className="list-plain example__reasons">
        {rows.map(([status, mark, text]) => (
          <li key={text} className="with-tick">
            <Tick status={status}>{mark}</Tick>
            <span>{text}</span>
          </li>
        ))}
      </ul>
    </Example>
  );
}

const CARDS = {
  applied: [
    ["UX Researcher", "Sample Company", "5 days"],
    ["Visual Designer", "Demo & Co", "2 days"],
  ],
  assessment: [["Design Lead", "Placeholder Ltd", "1 day"]],
  interview: [["Product Designer", "Example Studio", "Tomorrow, 14:30"]],
  offer: [["Service Designer", "Specimen Group", "today"]],
} as const;

export function PipelineDemo() {
  return (
    <Example caption="Example of the pipeline board, with made-up applications.">
      <div className="example__board">
        {STAGES.map(([stage, name]) => (
          <div key={stage} className="board__col" data-stage={stage}>
            <p className="board__title">{name}</p>
            {CARDS[stage].map(([title, company, note]) => (
              <div key={title} className="app-card">
                <b>{title}</b>
                <span className="muted">{company}</span>
                <span className="muted">{note}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </Example>
  );
}

export function PrepDemo() {
  const tasks = [
    ["done", "Read the role's requirements against your profile"],
    ["done", "Pick the experience that shows each one"],
    ["done", "Write a STAR answer in your own words"],
    ["missing", "Practise the likely questions"],
    ["missing", "Plan what you will ask them"],
  ] as const;
  return (
    <Example caption="Example of a preparation plan.">
      <div className="stack stack--tight">
        <p className="row row--between">
          <b>Interview plan: Product Designer</b>
          <span className="small muted">3 of 5 tasks done</span>
        </p>
        <Track value={3} max={5} />
      </div>
      <ul className="list-plain example__reasons">
        {tasks.map(([status, text]) => (
          <li key={text} className="with-tick">
            <Tick status={status} />
            <span>{text}</span>
          </li>
        ))}
      </ul>
      <p className="example__question">
        <span className="small muted">Likely question</span>
        <br />
        <b>Tell me about a time you changed a design after research.</b>
      </p>
    </Example>
  );
}

export function TelegramDemo() {
  return (
    <Example
      className="example--phones"
      caption="Examples of alerts you can turn on, and of the Mini App."
    >
      <div className="phone">
        <p className="phone__bar">SCREED bot</p>
        <div className="bubble">
          <b>New match</b>
          <br />
          The job, its score and the reasons, with a link to the listing.
        </div>
        <div className="bubble">
          <b>Interview tomorrow</b>
          <br />
          Two preparation tasks are still open.
        </div>
        <div className="bubble">
          <b>Follow-up due</b>
          <br />
          You asked to be reminded about this application.
        </div>
      </div>
      <div className="phone">
        <p className="phone__bar">SCREED</p>
        <p className="small muted">Next step</p>
        <p>
          <b>Prepare for your interview at Example Studio</b>
        </p>
        <Track value={3} max={5} />
        <p className="small muted">3 of 5 tasks done</p>
        <div className="phone__list">
          {STAGES.map(([stage, name, count]) => (
            <p key={stage} className="row row--between">
              <span className="stage" data-stage={stage}>
                {name}
              </span>
              <span className="num">{count}</span>
            </p>
          ))}
        </div>
        <span className="button button--telegram">Continue preparing</span>
      </div>
    </Example>
  );
}
