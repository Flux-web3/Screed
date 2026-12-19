import { cookies } from "next/headers";

import { apiRequest } from "@/lib/api/server";
import { forbiddenUnlessSameOrigin, json } from "@/lib/route-helpers";
import { SESSION_COOKIE, clearedCookieOptions } from "@/lib/session";

/** Revoke the API session and clear the cookie (cleared even if the API is down). */
export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (token) {
    await apiRequest("/v1/auth/logout", { method: "POST", token }).catch(() => null);
  }
  const response = json({ ok: true });
  response.cookies.set(SESSION_COOKIE, "", clearedCookieOptions());
  return response;
}
