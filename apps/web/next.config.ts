import type { NextConfig } from "next";

const PRIVATE_PATHS = [
  "/dashboard",
  "/saved",
  "/preferences",
  "/notifications",
  "/telegram",
  "/account",
  "/miniapp",
  "/login",
  "/register",
  "/auth/:path*",
  "/api/:path*",
];

// Telegram's web client embeds Mini Apps in an iframe; every other framing is refused.
const FRAME_ANCESTORS = "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: FRAME_ANCESTORS },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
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
