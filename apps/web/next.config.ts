import type { NextConfig } from "next";

const PRIVATE_PATHS = [
  "/dashboard",
  "/onboarding",
  "/matches",
  "/saved",
  "/searches",
  "/applications/:path*",
  "/prep/:path*",
  "/documents/:path*",
  "/profile/:path*",
  "/preferences",
  "/notifications",
  "/telegram",
  "/account",
  "/more",
  "/miniapp",
  "/login",
  "/register",
  "/auth/:path*",
  "/api/:path*",
  "/admin",
  "/admin/:path*",
];

// Telegram's web client embeds Mini Apps in an iframe; every other framing is refused.
const FRAME_ANCESTORS = "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org";

// HTTPS-only deployments (an https:// public origin) tell browsers to stay on HTTPS.
const HSTS = (process.env.NEXT_PUBLIC_SITE_URL ?? "").startsWith("https://")
  ? "max-age=31536000; includeSubDomains"
  : null;

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  experimental: {
    // When the connection drops, a tapped link waits and then finishes by itself.
    // Without this the framework falls back to a full page load, which leaves a
    // phone or the Telegram Mini App on the browser's own error page for good.
    useOffline: true,
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: FRAME_ANCESTORS },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          ...(HSTS ? [{ key: "Strict-Transport-Security", value: HSTS }] : []),
        ],
      },
      {
        source: "/ocr/:path*",
        headers: [{ key: "Cache-Control", value: "public, max-age=86400" }],
      },
      // Personal pages and the BFF must never be stored by shared caches or CDNs.
      ...PRIVATE_PATHS.map((source) => ({
        source,
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      })),
    ];
  },
};

export default nextConfig;
