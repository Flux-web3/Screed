import Link from "next/link";

export default function NotFound() {
  return (
    <section className="card empty-state">
      <h1>Page not found</h1>
      <p>The page you were looking for does not exist.</p>
      <Link href="/">Go to the home page</Link>
    </section>
  );
}
