import { TelegramLinkPanel } from "@/components/TelegramLinkPanel";
import { me } from "@/lib/api/server";
import { requireAccount } from "@/lib/guard";
import { safeNext } from "@/lib/navigation";

export const metadata = { title: "Telegram" };

export default async function TelegramPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  await requireAccount("/telegram");
  const raw = await searchParams;
  const next = safeNext(raw.next);
  const status = await me.telegram();
  const onboarding = status.configured && !status.linked;
  return (
    <>
      <h1>{onboarding ? "Connect Telegram to continue" : "Telegram"}</h1>
      {onboarding ? (
        <div className="stack" data-testid="telegram-onboarding">
          <p>
            SCREED sends job alerts only on Telegram, so your account needs a linked Telegram
            account before you can use your dashboard, preferences and saved searches.
          </p>
          <ol>
            <li>Create a one-time linking link below.</li>
            <li>Open it in Telegram and press Start in the SCREED bot.</li>
            <li>This page notices the link and takes you on automatically.</li>
          </ol>
        </div>
      ) : (
        <p className="muted">
          Link Telegram to receive job alerts and to open SCREED as a Telegram Mini App.
        </p>
      )}
      <TelegramLinkPanel status={status} next={next} />
    </>
  );
}
