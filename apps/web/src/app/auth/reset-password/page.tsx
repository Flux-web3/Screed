import Link from "next/link";

import { ResetConfirmForm, ResetRequestForm } from "@/components/AuthForms";
import { capabilities } from "@/lib/api/server";

export const metadata = {
  title: "Reset password",
  robots: { index: false },
  referrer: "no-referrer" as const,
};

export default async function ResetPasswordPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  const emailUnavailable = !token && (await capabilities())?.email_delivery === "unavailable";
  const minLength = Number(process.env.SCREED_PASSWORD_MIN_LENGTH || 12);
  return (
    <section className="card" style={{ maxWidth: 480, margin: "0 auto" }}>
      <h1>{token ? "Choose a new password" : "Reset your password"}</h1>
      {token ? (
        <ResetConfirmForm token={token} minLength={minLength} />
      ) : emailUnavailable ? (
        <div role="status" className="notice">
          <p>
            Password reset by email is not available yet: SCREED cannot send email right now, so no
            reset link would arrive.
          </p>
          <p>
            If you are signed in on another device, change your password from{" "}
            <Link href="/account">your account</Link>.
          </p>
        </div>
      ) : (
        <>
          <p className="muted">
            Enter your email and we will send a reset link if an account exists.
          </p>
          <ResetRequestForm />
        </>
      )}
    </section>
  );
}
