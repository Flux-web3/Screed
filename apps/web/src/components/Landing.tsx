/** Illustrations for the landing page. They show how SCREED works and never
 *  imitate a real listing, employer or result: every one is captioned as an example. */
import { BrandMark } from "./Brand";
import { HexProgress, Tick } from "./ui";

const EDGE = "M220 40 350 115V265L220 340 90 265V115z";
const STAGES = [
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
      {STAGES.map((stage) => (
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

export function MatchDemo() {
  const rows = [
    ["done", "✓", "Your target title appears in the job title"],
    ["done", "✓", "Remote, as you asked"],
    ["missing", "–", "Asks for a skill that is not in your profile"],
    ["missing", "?", "Salary: the listing does not say"],
  ] as const;
  return (
    <figure className="demo">
      <div className="score-row">
        <HexProgress value={78} label="Example match score" size={84} />
        <div>
          <b>Why this score</b>
          <p className="small muted">Four checks, each stated in plain words</p>
        </div>
      </div>
      <ul className="list-plain stack stack--tight small">
        {rows.map(([status, mark, text]) => (
          <li key={text} className="with-tick">
            <Tick status={status}>{mark}</Tick>
            <span>{text}</span>
          </li>
        ))}
      </ul>
      <figcaption>Example of a match explanation. Not a real listing.</figcaption>
    </figure>
  );
}

export function PipelineDemo() {
  const lanes = [
    ["applied", "Applied", 3],
    ["assessment", "Assessment", 1],
    ["interview", "Interview", 2],
    ["offer", "Offer", 1],
  ] as const;
  return (
    <figure className="demo">
      <div className="demo-lanes" aria-hidden="true">
        {lanes.map(([stage, name, cards]) => (
          <div key={stage} data-stage={stage}>
            {name}
            {Array.from({ length: cards }, (_, i) => (
              <i key={i} data-active={i === 0 ? "" : undefined} />
            ))}
          </div>
        ))}
      </div>
      <figcaption>Example of the pipeline board, with placeholder cards.</figcaption>
    </figure>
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
    <figure className="demo">
      <div className="score-row">
        <HexProgress value={3} max={5} label="Example: 3 of 5 tasks done" size={84}>
          3/5
        </HexProgress>
        <div>
          <b>Interview plan</b>
          <p className="small muted">Built from the listing and your own record</p>
        </div>
      </div>
      <ul className="list-plain stack stack--tight small">
        {tasks.map(([status, text]) => (
          <li key={text} className="with-tick">
            <Tick status={status} />
            <span>{text}</span>
          </li>
        ))}
      </ul>
      <figcaption>Example of a preparation plan.</figcaption>
    </figure>
  );
}

export function TelegramDemo() {
  return (
    <figure className="demo demo--bare">
      <div className="phone" aria-hidden="true">
        <div className="phone__screen">
          <b>SCREED</b>
          <div className="bubble">
            <b>New match</b>
            <br />
            Job title, company and score, with the reasons and a link to the listing.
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
          <span className="button button--small">Open SCREED</span>
        </div>
      </div>
      <figcaption>Example of the kinds of message you can turn on.</figcaption>
    </figure>
  );
}
