import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/config";

const PRIVATE = [
  "/api/",
  "/dashboard",
  "/saved",
  "/preferences",
  "/notifications",
  "/telegram",
  "/account",
  "/miniapp",
  "/login",
  "/register",
  "/auth/",
  "/admin",
];

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: PRIVATE }],
    sitemap: `${siteUrl()}/sitemap.xml`,
  };
}
