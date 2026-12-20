import { apiRequest } from "@/lib/api/server";
import type { SessionToken } from "@/lib/api/types";
import { forbiddenUnlessSameOrigin, json, readJson, relayError } from "@/lib/route-helpers";
import { SESSION_COOKIE, sessionCookieOptions } from "@/lib/session";

/**
 * Mini App sign-in. Forwards the raw signed `initData` string to the API,
 * which verifies the Telegram signature and freshness and signs in only an
 * already-linked account. This handler never interprets the payload and has
 * no access to the bot token.
 */
export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  let body: { init_data?: unknown };
  try {
    body = (await readJson(request, 8192)) as typeof body;
  } catch {
    return json({ detail: "Invalid request.", code: "bad_request" }, 400);
  }
  if (typeof body.init_data !== "string" || !body.init_data) {
    return json(
      { detail: "Open SCREED from Telegram to sign in.", code: "invalid_init_data" },
      401,
    );
  }
  const upstream = await apiRequest("/v1/auth/telegram/miniapp", {
    method: "POST",
    body: { init_data: body.init_data },
  });
  if (!upstream.ok) return relayError(upstream);
  const session = (await upstream.json()) as SessionToken;
  const response = json({ ok: true, expires_at: session.expires_at });
  response.cookies.set(
    SESSION_COOKIE,
    session.access_token,
    sessionCookieOptions(session.expires_at, { miniApp: true }),
  );
  return response;
}
