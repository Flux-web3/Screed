import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/config";

/** Public entry points only; job pages are discovered through the search page. */
export default function sitemap(): MetadataRoute.Sitemap {
  const base = siteUrl();
  return [{ url: `${base}/` }, { url: `${base}/jobs` }, { url: `${base}/support` }];
}
