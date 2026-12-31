import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/config";

const PRIVATE = [
  "/api/",
  "/dashboard",
  "/onboarding",
  "/matches",
  "/saved",
  "/viewed",
  "/not-interested",
  "/hidden",
  "/searches",
  "/applications",
  "/prep",
  "/documents",
  "/profile",
  "/more",
  "/preferences",
  "/notifications",
  "/telegram",
  "/account",
  "/miniapp",
  "/login",
  "/register",
  "/auth/",
  "/admin",
  "/owner",
];

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: PRIVATE }],
    sitemap: `${siteUrl()}/sitemap.xml`,
  };
}
