import { AdminLoginForm } from "@/components/admin/AdminLoginForm";

export const metadata = { title: "Sign in" };

export default async function AdminLoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const expired = (await searchParams).expired === "1";
  return (
    <section className="card admin-login">
      <h1>Operator console</h1>
      <p className="muted">
        Read-only source readiness and coverage diagnostics. Sign in with the API&apos;s admin
        token. It is checked by the API and kept only in a cookie for this console.
      </p>
      {expired ? (
        <p className="notice notice--warning" role="status">
          Your operator session ended or the token is no longer accepted. Sign in again.
        </p>
      ) : null}
      <AdminLoginForm />
    </section>
  );
}
