import Link from "next/link";

import { RegisterForm } from "@/components/AuthForms";
import { AuthPage } from "@/components/AuthPage";
import { TelegramLogin } from "@/components/TelegramLogin";

export const metadata = { title: "Create account", robots: { index: false } };

export default function RegisterPage() {
  const minLength = Number(process.env.SCREED_PASSWORD_MIN_LENGTH || 12);
  return (
    <AuthPage
      title="Create your account"
      lede="Continue with Telegram and one account works in the bot, the Mini App and here."
    >
      <TelegramLogin next="/onboarding" />
      <details className="auth__alt">
        <summary>Register with email instead</summary>
        <p className="muted small">
          You will connect Telegram right after signing in, because alerts are sent only there.
        </p>
        <RegisterForm minLength={minLength} />
      </details>
      <p className="muted auth__foot">
        Already have an account? <Link href="/login">Sign in</Link>
      </p>
    </AuthPage>
  );
}
