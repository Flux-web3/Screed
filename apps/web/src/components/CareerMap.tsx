import Link from "next/link";

import type { CareerArea } from "@/lib/career-map";

import { Fold } from "./Fold";
import { Tick } from "./ui";

// The sides of the hexagon, clockwise from the top, each stopping short of the corners.
const CORNERS = [
  [60, 8],
  [106, 34.5],
  [106, 87.5],
  [60, 114],
  [14, 87.5],
  [14, 34.5],
] as const;
const SIDES = CORNERS.map(([x1, y1], i) => {
  const [x2, y2] = CORNERS[(i + 1) % 6]!;
  const at = (t: number) => `${(x1 + (x2 - x1) * t).toFixed(1)} ${(y1 + (y2 - y1) * t).toFixed(1)}`;
  return `M${at(0.1)}L${at(0.9)}`;
});

/** One side of the hexagon per area. A side lights up when that area is in place. */
export function CareerHexagon({ areas }: { areas: Pick<CareerArea, "key" | "done">[] }) {
  const done = areas.filter((area) => area.done).length;
  return (
    <div className="career-hex" aria-hidden="true">
      <svg viewBox="0 0 120 122" fill="none">
        <defs>
          <linearGradient
            id="career-hex"
            gradientUnits="userSpaceOnUse"
            x1="14"
            y1="10"
            x2="106"
            y2="112"
          >
            <stop offset="0" stopColor="var(--stage-applied)" />
            <stop offset="0.5" stopColor="var(--accent)" />
            <stop offset="1" stopColor="var(--stage-offer)" />
          </linearGradient>
        </defs>
        {areas.map((area, i) => (
          <path
            key={area.key}
            d={SIDES[i]}
            className={area.done ? "career-hex__on" : undefined}
            stroke={area.done ? "url(#career-hex)" : "var(--track)"}
            strokeWidth="9"
            pathLength={100}
            style={{ animationDelay: `${i * 70}ms` }}
          />
        ))}
      </svg>
      <div>
        <b className="num">{done}</b>
        <span>of {areas.length}</span>
      </div>
    </div>
  );
}

/** The hexagon with its key: what is in place, and what would put the rest there. */
export function CareerMap({ areas }: { areas: CareerArea[] }) {
  const done = areas.filter((area) => area.done).length;
  return (
    <section className="career-map" aria-labelledby="map-title">
      <Fold id="map-title" title="Career map" hint={`${done} of ${areas.length}`}>
        <div className="career-map__head">
          <CareerHexagon areas={areas} />
          <p className="small muted">
            {done === areas.length
              ? "All six areas are in place."
              : `${done} of ${areas.length} areas in place. A side lights up once there is something in it.`}
          </p>
        </div>
        <ul className="career-map__key">
          {areas.map((area) => (
            <li key={area.key}>
              <Link href={area.href}>
                <Tick status={area.done ? "done" : "missing"} />
                <span>
                  {area.label}
                  <span className="visually-hidden">
                    {area.done ? " (in place)" : " (not yet)"}:{" "}
                  </span>
                </span>
                <span className="muted">{area.detail}</span>
              </Link>
            </li>
          ))}
        </ul>
      </Fold>
    </section>
  );
}
