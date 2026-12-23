import Link from "next/link";

export default function NotFound() {
  return (
    <section className="empty-state">
      <h1>Page not found</h1>
      <p>
        The page you were looking for does not exist, or it belongs to another account. Check the
        address, or start again from one of these.
      </p>
      <div className="row">
        <Link className="button" href="/jobs">
          Find jobs
        </Link>
        <Link className="button button--secondary" href="/">
          Go to the home page
        </Link>
      </div>
    </section>
  );
}
