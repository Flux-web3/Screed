import "server-only";

import { NextResponse } from "next/server";

import { csrfOk, requestOrigin } from "./bff";
import { configuredSiteOrigin, trustProxyHeaders } from "./config";

/** Responses from the BFF are private and never cached. */
export const NO_STORE = { "Cache-Control": "private, no-store", Vary: "Cookie" };

export function json(body: unknown, status = 200): NextResponse {
  return NextResponse.json(body, { status, headers: NO_STORE });
}

export function forbiddenUnlessSameOrigin(request: Request): NextResponse | null {
  // The configured public origin always counts; the derived one covers local
  // development without NEXT_PUBLIC_SITE_URL.
  const allowed = [requestOrigin(request.url, request.headers, trustProxyHeaders())];
  const site = configuredSiteOrigin();
  if (site) allowed.push(site);
  if (csrfOk(request.method, request.headers, allowed)) {
    return null;
  }
  return json({ detail: "Cross-site request refused.", code: "csrf_failed" }, 403);
}

export async function readJson(request: Request, limit = 16_384): Promise<unknown> {
  const text = await request.text();
  if (text.length > limit) throw new Error("too_large");
  return text ? JSON.parse(text) : {};
}

/** Pass the API's JSON error through unchanged (it is already client-safe). */
export async function relayError(response: Response): Promise<NextResponse> {
  const text = await response.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : { detail: "Request failed", code: "request_failed" };
  } catch {
    body = { detail: "Request failed", code: "request_failed" };
  }
  return json(body, response.status);
}
