import Link from "next/link";

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="container">
        <nav aria-label="Footer">
          <ul>
            <li>
              <Link href="/jobs">Find jobs</Link>
            </li>
            <li>
              <Link href="/login">Sign in with Telegram</Link>
            </li>
            <li>
              <Link href="/miniapp">Telegram Mini App</Link>
            </li>
            <li>
              <Link href="/privacy">Privacy (draft)</Link>
            </li>
            <li>
              <Link href="/terms">Terms (draft)</Link>
            </li>
          </ul>
        </nav>
        <p className="small">
          SCREED lists jobs from approved sources and links to the original posting to apply. Facts
          a source does not state — such as salary — are shown as unknown, never estimated.
        </p>
      </div>
    </footer>
  );
}
