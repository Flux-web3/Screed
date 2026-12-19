import { ResetConfirmForm, ResetRequestForm } from "@/components/AuthForms";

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
  const minLength = Number(process.env.SCREED_PASSWORD_MIN_LENGTH || 12);
  return (
    <section className="card" style={{ maxWidth: 480, margin: "0 auto" }}>
      <h1>{token ? "Choose a new password" : "Reset your password"}</h1>
      {token ? (
        <ResetConfirmForm token={token} minLength={minLength} />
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
