import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { apiRequest } from "@/lib/api/server";
import { proxyDecision } from "@/lib/bff";
import { NO_STORE, forbiddenUnlessSameOrigin, json } from "@/lib/route-helpers";
import { SESSION_COOKIE, clearSession } from "@/lib/session";

type Context = { params: Promise<{ path: string[] }> };

const MAX_BODY = 65_536;

async function handle(request: Request, context: Context): Promise<NextResponse> {
  const { path } = await context.params;
  const decision = proxyDecision(path, request.method);
  if (!decision.allowed) {
    return json({ detail: "Not found.", code: "not_found" }, decision.status);
  }
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;

  let token: string | null = null;
  if (decision.authenticated) {
    token = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
    if (!token)
      return json({ detail: "Please sign in to continue.", code: "not_authenticated" }, 401);
  }
  if (decision.session === "optional") token = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
  let body: unknown;
  if (request.method !== "GET" && request.method !== "DELETE") {
    const text = await request.text();
    if (text.length > MAX_BODY)
      return json({ detail: "Request too large.", code: "too_large" }, 413);
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        return json({ detail: "Invalid JSON.", code: "bad_request" }, 400);
      }
    }
  } else if (request.method === "DELETE") {
    const text = await request.text();
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        return json({ detail: "Invalid JSON.", code: "bad_request" }, 400);
      }
    }
  }
  const search = new URL(request.url).search;
  let upstream: Response;
  try {
    upstream = await apiRequest(`/v1/${path.join("/")}${search}`, {
      method: request.method,
      token,
      body,
    });
  } catch {
    return json(
      { detail: "SCREED is unreachable right now. Please try again.", code: "api_unreachable" },
      503,
    );
  }
  const headers = new Headers(NO_STORE);
  const type = upstream.headers.get("content-type");
  if (type) headers.set("Content-Type", type);
  const disposition = upstream.headers.get("content-disposition");
  if (disposition) headers.set("Content-Disposition", disposition);
  // The account export has no size limit, and hosts limit responses sent in one piece.
  const streamed = path.join("/") === "me/export" && upstream.ok;
  const payload =
    upstream.status === 204 ? null : streamed ? upstream.body : await upstream.arrayBuffer();
  const response = new NextResponse(payload, {
    status: upstream.status,
    headers,
  });
  if (upstream.status === 401 && decision.authenticated) {
    // The API no longer accepts this session (expired or revoked).
    clearSession(response.headers);
  }
  return response;
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
