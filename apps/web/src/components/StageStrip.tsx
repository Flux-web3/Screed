import Link from "next/link";

import { OPEN_STATUSES, SENT_STATUSES, statusLabel } from "@/lib/applications";

/**
 * Where every application stands: one slanted segment per stage with its count,
 * each a link that filters the board. Closed ones sit apart: they are not a stage.
 */
export function StageStrip({
  byStatus,
  current = "",
  label = "Applications by stage",
  sentOnly = false,
}: {
  byStatus: Record<string, number>;
  /** The stage the list is filtered to, if any. */
  current?: string;
  label?: string;
  /** Leave out the stages before applying (analytics count sent ones only). */
  sentOnly?: boolean;
}) {
  const stages = sentOnly ? SENT_STATUSES : OPEN_STATUSES;
  const link = (status: string) => ({
    // Choosing the stage already shown clears the filter.
    href: status === current ? "/applications" : `/applications?status=${status}`,
    "aria-current": status === current ? ("true" as const) : undefined,
  });
  const closed = ["rejected", "withdrawn"].filter((status) => byStatus[status]);
  return (
    <div className="stage-strip">
      <ul className="stage-strip__open" aria-label={label} data-long={!sentOnly || undefined}>
        {stages.map((status) => (
          <li key={status}>
            <Link {...link(status)} data-stage={status} data-empty={!byStatus[status]}>
              <b className="num">{byStatus[status] ?? 0}</b> {statusLabel(status)}
            </Link>
          </li>
        ))}
      </ul>
      {closed.length ? (
        <ul className="stage-strip__closed" aria-label="Rejected and withdrawn">
          {closed.map((status) => (
            <li key={status}>
              <Link {...link(status)}>
                {statusLabel(status)} <b className="num">{byStatus[status]}</b>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
