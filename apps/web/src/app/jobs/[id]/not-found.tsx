import Link from "next/link";

export default function JobNotFound() {
  return (
    <section className="card empty-state">
      <h1>Job not found</h1>
      <p>This job does not exist or is no longer available.</p>
      <Link href="/jobs">Browse jobs</Link>
    </section>
  );
}
