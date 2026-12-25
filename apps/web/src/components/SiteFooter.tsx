import Link from "next/link";

export function SiteFooter({ workspace = false }: { workspace?: boolean }) {
  const legal = (
    <>
      <li>
        <Link href="/support">Support</Link>
      </li>
      <li>
        <Link href="/privacy">Privacy (draft)</Link>
      </li>
      <li>
        <Link href="/terms">Terms (draft)</Link>
      </li>
    </>
  );
  if (workspace) {
    return (
      <footer className="site-footer">
        <div className="container">
          <nav aria-label="Footer">
            <ul>{legal}</ul>
          </nav>
        </div>
      </footer>
    );
  }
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
            {legal}
          </ul>
        </nav>
        <p className="measure">
          SCREED lists jobs from other sites and links to the original posting to apply. Facts a
          source does not state, such as salary, are shown as unknown and never estimated.
        </p>
      </div>
    </footer>
  );
}
