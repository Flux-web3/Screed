import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { MiniAppTabBar } from "@/components/MiniAppTabBar";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { TelegramBridge } from "@/components/TelegramBridge";
import { siteUrl } from "@/lib/config";
import { sessionToken } from "@/lib/api/server";

import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl()),
  title: { default: "SCREED — job discovery", template: "%s · SCREED" },
  description:
    "SCREED is a Telegram-first job discovery and career platform: search verified jobs, get matches explained, and manage applications in Telegram.",
  applicationName: "SCREED",
  openGraph: { siteName: "SCREED", type: "website" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const signedIn = Boolean(await sessionToken());
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        <TelegramBridge />
        <SiteHeader signedIn={signedIn} />
        <main id="main" tabIndex={-1}>
          <div className="container">{children}</div>
        </main>
        <SiteFooter />
        {signedIn ? <MiniAppTabBar /> : null}
      </body>
    </html>
  );
}
