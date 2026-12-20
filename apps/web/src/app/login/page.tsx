import Link from "next/link";
import { redirect } from "next/navigation";

import { LoginForm } from "@/components/AuthForms";
import { sessionToken } from "@/lib/api/server";
import { safeNext } from "@/lib/navigation";

export const metadata = { title: "Sign in", robots: { index: false } };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const next = safeNext((await searchParams).next);
  if (await sessionToken()) redirect(next);
  return (
    <section className="card" style={{ maxWidth: 480, margin: "0 auto" }}>
      <h1>Sign in</h1>
      <LoginForm next={next} />
      <p className="muted">
        New to SCREED? <Link href="/register">Create an account</Link>
      </p>
    </section>
  );
}
