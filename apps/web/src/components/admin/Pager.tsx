import Link from "next/link";

import { PAGE_SIZE, adminPageHref } from "@/lib/admin";

export function Pager({
  path,
  query,
  offset,
  hasMore,
}: {
  path: string;
  query: URLSearchParams;
  offset: number;
  hasMore: boolean;
}) {
  if (offset === 0 && !hasMore) return null;
  return (
    <nav aria-label="Pages" className="pagination">
      {offset > 0 ? (
        <Link href={adminPageHref(path, query, Math.max(0, offset - PAGE_SIZE))}>Previous</Link>
      ) : null}
      <span className="muted small">From item {offset + 1}</span>
      {hasMore ? <Link href={adminPageHref(path, query, offset + PAGE_SIZE)}>Next</Link> : null}
    </nav>
  );
}
