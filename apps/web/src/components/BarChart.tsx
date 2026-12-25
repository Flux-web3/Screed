"use client";

import { useState, type PointerEvent } from "react";

import { barLabel, scaleTop, type Bar } from "@/lib/owner";

/**
 * One measure over time. The page gives the same numbers in a table, so this is a
 * picture to assistive technology; pointing at or touching a bar shows its number.
 */
export function BarChart({ bars, name, unit }: { bars: Bar[]; name: string; unit: string }) {
  const [active, setActive] = useState<number | null>(null);
  const highest = Math.max(...bars.map((bar) => bar.value));
  const top = scaleTop(highest);
  const point = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * bars.length);
    setActive(Math.min(bars.length - 1, Math.max(0, index)));
  };
  const shown = active === null ? null : bars[active];
  const first = bars[0]!;
  const last = bars[bars.length - 1]!;
  return (
    <figure className="bar-chart">
      <p className="bar-chart__readout small" aria-hidden="true">
        {shown ? (
          <>
            <strong>{shown.value}</strong> {unit}, {barLabel(shown)}
          </>
        ) : (
          <span className="muted">Touch or point at a bar for its number</span>
        )}
      </p>
      <div
        className="bar-chart__plot"
        role="img"
        aria-label={`${name}, ${barLabel({ ...first, to: last.to })}. Highest: ${highest}. The table has every number.`}
        onPointerMove={point}
        onPointerDown={point}
        onPointerLeave={() => setActive(null)}
      >
        <span className="bar-chart__top">{top}</span>
        {bars.map((bar, index) => (
          <span key={bar.from} className="bar-chart__slot" data-active={index === active}>
            <span style={{ height: `${(bar.value / top) * 100}%` }} />
          </span>
        ))}
      </div>
      <p className="bar-chart__ends small muted" aria-hidden="true">
        <span>{barLabel({ ...first, to: first.from })}</span>
        <span>{barLabel({ ...last, from: last.to })}</span>
      </p>
    </figure>
  );
}
