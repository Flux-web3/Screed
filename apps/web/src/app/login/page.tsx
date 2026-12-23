import Link from "next/link";
import { redirect } from "next/navigation";

import { LoginForm } from "@/components/AuthForms";
import { AuthPage } from "@/components/AuthPage";
import { TelegramLogin } from "@/components/TelegramLogin";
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
    <AuthPage
      title="Sign in to SCREED"
      lede="Use the same Telegram account as in the bot and the Mini App. No password needed."
    >
      <TelegramLogin next={next} />
      <details className="auth__alt">
        <summary>Sign in with email instead</summary>
        <LoginForm next={next} />
      </details>
      <p className="muted auth__foot">
        New here? Continuing with Telegram creates your account. You can also{" "}
        <Link href="/register">register with email</Link>.
      </p>
    </AuthPage>
  );
}
