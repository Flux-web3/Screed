import Link from "next/link";
import { redirect } from "next/navigation";

import { LoginForm } from "@/components/AuthForms";
import { AuthPage } from "@/components/AuthPage";
import { MiniAppReturn } from "@/components/MiniAppReturn";
import { TelegramLogin } from "@/components/TelegramLogin";
import { ApiError } from "@/lib/api/errors";
import { me, sessionToken } from "@/lib/api/server";
import { safeNext } from "@/lib/navigation";

export const metadata = { title: "Sign in", robots: { index: false } };

/** A cookie alone is not enough: its session may have been ended on another
 *  device, and sending that browser back to `next` would loop. */
async function signedIn(): Promise<boolean> {
  if (!(await sessionToken())) return false;
  try {
    await me.account();
    return true;
  } catch (caught) {
    return !(caught instanceof ApiError && caught.status === 401);
  }
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const next = safeNext((await searchParams).next);
  if (await signedIn()) redirect(next);
  return (
    <AuthPage
      title="Sign in to SCREED"
      lede="Use the same Telegram account as in the bot and the Mini App. No password needed."
    >
      <MiniAppReturn next={next} />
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
