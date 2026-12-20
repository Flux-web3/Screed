import Link from "next/link";

import { RegisterForm } from "@/components/AuthForms";

export const metadata = { title: "Create account", robots: { index: false } };

export default function RegisterPage() {
  const minLength = Number(process.env.SCREED_PASSWORD_MIN_LENGTH || 12);
  return (
    <section className="card" style={{ maxWidth: 480, margin: "0 auto" }}>
      <h1>Create your account</h1>
      <p className="muted">Free. Alerts stay off until you turn them on.</p>
      <RegisterForm minLength={minLength} />
      <p className="muted" style={{ marginTop: 16 }}>
        Already have an account? <Link href="/login">Sign in</Link>
      </p>
    </section>
  );
}
