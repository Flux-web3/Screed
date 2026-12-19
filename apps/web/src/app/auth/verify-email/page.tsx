import Link from "next/link";

import { VerifyEmail } from "@/components/AuthForms";

export const metadata = {
  title: "Verify email",
  robots: { index: false },
  referrer: "no-referrer" as const,
};

export default async function VerifyEmailPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  return (
    <section className="card" style={{ maxWidth: 480, margin: "0 auto" }}>
      <h1>Verify your email</h1>
      {token ? (
        <VerifyEmail token={token} />
      ) : (
        <p>
          This link is incomplete. Open the link from your email again, or request a new one from
          your <Link href="/account">account page</Link>.
        </p>
      )}
    </section>
  );
}
