import { MiniAppEntry } from "@/components/MiniAppEntry";

export const metadata = { title: "Telegram Mini App", robots: { index: false, follow: false } };

export default function MiniAppPage() {
  return <MiniAppEntry />;
}
