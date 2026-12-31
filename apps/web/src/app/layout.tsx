import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { cookies } from "next/headers";
import { Suspense, type ReactNode } from "react";

import { AppFrame } from "@/components/AppFrame";
import { ConnectionNotice } from "@/components/ConnectionNotice";
import { PageProgress } from "@/components/PageProgress";
import { TelegramBridge } from "@/components/TelegramBridge";
import { sessionToken } from "@/lib/api/server";
import { siteUrl } from "@/lib/config";
import { THEME_COOKIE, parseTheme } from "@/lib/theme";

import "./globals.css";

// Geologica (SIL Open Font License, fonts/OFL.txt), served from this site only.
const latin = localFont({
  src: "./fonts/geologica-latin.woff2",
  variable: "--font-latin",
  weight: "100 900",
  display: "swap",
  adjustFontFallback: "Arial",
});
const extended = localFont({
  src: "./fonts/geologica-latin-ext.woff2",
  variable: "--font-ext",
  weight: "100 900",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "unicode-range", value: "U+0100-02FF, U+0329, U+1D00-1E9F, U+1EF2-1EFF, U+20A0-20C0" },
  ],
});
// Letters with dots below and stacked accents: Yoruba and Igbo names, and Vietnamese.
const dotted = localFont({
  src: "./fonts/geologica-vietnamese.woff2",
  variable: "--font-dotted",
  weight: "100 900",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [{ prop: "unicode-range", value: "U+0300-0323, U+1EA0-1EF1" }],
});

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl()),
  title: { default: "SCREED: find work that fits, and see it through", template: "%s · SCREED" },
  description:
    "SCREED finds verified jobs that fit you, explains every match, and keeps your applications, interview preparation and documents together, on the web and in Telegram.",
  applicationName: "SCREED",
  openGraph: { siteName: "SCREED", type: "website" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#eef1f8" },
    { media: "(prefers-color-scheme: dark)", color: "#050816" },
  ],
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const signedIn = Boolean(await sessionToken());
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);
  return (
    <html
      lang="en"
      className={`${latin.variable} ${extended.variable} ${dotted.variable}`}
      data-theme={theme === "system" ? undefined : theme}
      // The Mini App bridge sets data attributes and theme colours on <html>.
      suppressHydrationWarning
    >
      <body>
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        <TelegramBridge />
        <Suspense>
          <PageProgress />
        </Suspense>
        <AppFrame signedIn={signedIn} theme={theme}>
          {children}
        </AppFrame>
        <ConnectionNotice />
      </body>
    </html>
  );
}
