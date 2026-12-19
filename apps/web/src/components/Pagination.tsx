import Link from "next/link";

export function Pagination({
  firstHref,
  nextHref,
  isFirst,
}: {
  firstHref: string;
  nextHref: string | null;
  isFirst: boolean;
}) {
  if (isFirst && !nextHref) return null;
  return (
    <nav className="pagination" aria-label="Pagination">
      {isFirst ? <span /> : <Link href={firstHref}>← First page</Link>}
      {nextHref ? (
        <Link href={nextHref} rel="next">
          Next page →
        </Link>
      ) : (
        <span className="muted">End of results</span>
      )}
    </nav>
  );
}
