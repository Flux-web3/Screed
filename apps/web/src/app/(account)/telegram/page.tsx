import Link from "next/link";

import { SetupSteps } from "@/components/SetupSteps";
import { TelegramLinkPanel } from "@/components/TelegramLinkPanel";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireAccount } from "@/lib/guard";
import { setupSteps } from "@/lib/onboarding";
import { safeNext } from "@/lib/navigation";

export const metadata = { title: "Telegram" };

export default async function TelegramPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  await requireAccount("/telegram", searchParams);
  const raw = await searchParams;
  const next = safeNext(raw.next);
  const status = await me.telegram();
  const onboarding = status.configured && !status.linked;
  if (!status.configured && !status.linked) {
    return (
      <>
        <h1>Telegram is temporarily unavailable</h1>
        <div className="stack" data-testid="telegram-unavailable">
          <p className="notice notice--warning" role="status">
            SCREED needs a linked Telegram account before you can use your dashboard, preferences
            and saved searches, but Telegram linking is not configured on this server right now.
            This is a service problem, not something wrong with your account.
          </p>
          <p>
            Please try again later. Your account and data are safe. You can still{" "}
            <Link href="/account">manage your account</Link> (export your data, delete your account
            or sign out), and browse <Link href="/jobs">public job listings</Link>.
          </p>
        </div>
      </>
    );
  }
  // Nothing else is known before Telegram is linked: the later steps are still to come.
  const steps = setupSteps({ sections: [], resumes: 0, alertsOn: false }).map((s) => ({
    ...s,
    done: false,
  }));
  if (!onboarding)
    return (
      <div className="stack narrow">
        <PageHead
          title="Telegram"
          lede="Link Telegram to receive job alerts and to open SCREED as a Telegram Mini App."
        />
        <TelegramLinkPanel status={status} next={next} />
      </div>
    );
  return (
    <div className="onboard">
      <aside className="onboard__rail" aria-label="Your setup">
        <SetupSteps steps={steps} current="connect" links={false} />
      </aside>
      <div className="onboard__step">
        <header className="stack stack--tight" data-testid="telegram-onboarding">
          <h1>Connect Telegram to continue</h1>
          <p className="onboard__why">
            SCREED sends job alerts only on Telegram, so your account needs a linked Telegram
            account before you can use your dashboard, preferences and saved searches.
          </p>
        </header>
        <TelegramLinkPanel status={status} next={next} />
      </div>
    </div>
  );
}
