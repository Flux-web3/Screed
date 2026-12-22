import Link from "next/link";

import { RegisterForm } from "@/components/AuthForms";
import { TelegramLogin } from "@/components/TelegramLogin";

export const metadata = { title: "Create account", robots: { index: false } };

export default function RegisterPage() {
  const minLength = Number(process.env.SCREED_PASSWORD_MIN_LENGTH || 12);
  return (
    <section className="auth">
      <h1 className="auth__title">Join SCREED</h1>
      <p className="auth__lead">
        SCREED lives in Telegram. Continue with Telegram to create your account in one tap — it
        works in the bot, the Mini App and here.
      </p>
      <TelegramLogin next="/dashboard" />
      <details className="auth__alt">
        <summary>Register with email instead</summary>
        <p className="muted">
          Email accounts are welcome. You will connect Telegram next — alerts and the app run there.
        </p>
        <RegisterForm minLength={minLength} />
      </details>
      <p className="muted auth__foot">
        Already have an account? <Link href="/login">Sign in</Link>
      </p>
    </section>
  );
}
