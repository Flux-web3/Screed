import { TelegramLinkPanel } from "@/components/TelegramLinkPanel";
import { me } from "@/lib/api/server";
import { requireAccount } from "@/lib/guard";

export const metadata = { title: "Telegram" };

export default async function TelegramPage() {
  await requireAccount("/telegram");
  const status = await me.telegram();
  return (
    <>
      <h1>Telegram</h1>
      <p className="muted">
        Link Telegram to receive job alerts and to open SCREED as a Telegram Mini App.
      </p>
      <TelegramLinkPanel status={status} />
    </>
  );
}
