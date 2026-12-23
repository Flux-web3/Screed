import Link from "next/link";

import { STATUSES, statusLabel } from "@/lib/applications";

/** Where every application stands: one proportional bar, and its key as filters. */
export function Funnel({
  byStatus,
  label = "Applications by stage",
}: {
  byStatus: Record<string, number>;
  label?: string;
}) {
  const present = STATUSES.filter((status) => byStatus[status]);
  return (
    <div className="funnel">
      <div className="funnel__bar" aria-hidden="true">
        {present.map((status) => (
          <span key={status} data-stage={status} style={{ flexGrow: byStatus[status] }} />
        ))}
      </div>
      <ul className="funnel__key" aria-label={label}>
        {present.map((status) => (
          <li key={status}>
            <Link className="stage" data-stage={status} href={`/applications?status=${status}`}>
              {statusLabel(status)} <b className="num">{byStatus[status]}</b>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
