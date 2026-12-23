import Link from "next/link";

export default function JobNotFound() {
  return (
    <section className="empty-state">
      <h1>Job not found</h1>
      <p>This job does not exist or is no longer available.</p>
      <Link className="button" href="/jobs">
        Browse jobs
      </Link>
    </section>
  );
}
