/**
 * Resume upload: forwards the file's bytes to the API unchanged. The general
 * JSON proxy caps bodies at 64 KB, so uploads get this dedicated route with
 * its own limit. The bytes are never stored or logged here.
 */
import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { apiRequest } from "@/lib/api/server";
import { NO_STORE, forbiddenUnlessSameOrigin, json } from "@/lib/route-helpers";
import { SESSION_COOKIE, clearedCookieOptions } from "@/lib/session";

/** Slightly above the API's default limit, which is the one that applies. */
const MAX_UPLOAD = 2 * 1024 * 1024 + 1024;
const TYPES = new Set([
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/octet-stream",
]);

export async function POST(request: Request): Promise<NextResponse> {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token)
    return json({ detail: "Please sign in to continue.", code: "not_authenticated" }, 401);
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_UPLOAD) {
    return json(
      { detail: "The file is larger than the upload limit (2 MB).", code: "too_large" },
      413,
    );
  }
  const type =
    (request.headers.get("content-type") ?? "application/octet-stream").split(";")[0] ??
    "application/octet-stream";
  if (!TYPES.has(type)) {
    return json(
      { detail: "Only PDF and Word (.docx) files are supported.", code: "unsupported_type" },
      415,
    );
  }
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > MAX_UPLOAD) {
    return json(
      { detail: "The file is larger than the upload limit (2 MB).", code: "too_large" },
      413,
    );
  }
  const filename = (request.headers.get("x-filename") ?? "resume").slice(0, 200);
  let upstream: Response;
  try {
    upstream = await apiRequest("/v1/me/resumes", {
      method: "POST",
      token,
      rawBody: bytes,
      headers: { "Content-Type": type, "X-Filename": encodeURIComponent(filename) },
    });
  } catch {
    return json(
      { detail: "SCREED is unreachable right now. Please try again.", code: "api_unreachable" },
      503,
    );
  }
  const headers = new Headers(NO_STORE);
  headers.set("Content-Type", upstream.headers.get("content-type") ?? "application/json");
  const response = new NextResponse(await upstream.arrayBuffer(), {
    status: upstream.status,
    headers,
  });
  if (upstream.status === 401) response.cookies.set(SESSION_COOKIE, "", clearedCookieOptions());
  return response;
}
