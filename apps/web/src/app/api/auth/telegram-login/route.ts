import { cookies } from "next/headers";

import { apiRequest } from "@/lib/api/server";
import type { SessionToken } from "@/lib/api/types";
import { forbiddenUnlessSameOrigin, json, readJson, relayError } from "@/lib/route-helpers";
import { secureCookies } from "@/lib/config";
import { clearedCookieOptions, startSession } from "@/lib/session";

/**
 * Website sign-in approved in the Telegram bot.
 *
 * `start` asks the API for a request and keeps its poll token in a short-lived
 * httpOnly cookie (page JavaScript never sees it); the page shows the confirm
 * word and the bot deep link. `poll` exchanges the token once the user taps
 * Approve in Telegram, and sets the normal session cookie.
 */
const POLL_COOKIE = "screed_tg_login";

type Start = { deep_link: string; poll_token: string; confirm_word: string; expires_at: string };

export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  let body: { action?: unknown };
  try {
    body = (await readJson(request, 1024)) as typeof body;
  } catch {
    return json({ detail: "Invalid request.", code: "bad_request" }, 400);
  }
  if (body.action === "start") {
    const upstream = await apiRequest("/v1/auth/telegram/login", { method: "POST" });
    if (!upstream.ok) return relayError(upstream);
    const started = (await upstream.json()) as Start;
    const response = json({
      deep_link: started.deep_link,
      confirm_word: started.confirm_word,
      expires_at: started.expires_at,
    });
    response.cookies.set(POLL_COOKIE, started.poll_token, {
      httpOnly: true,
      secure: secureCookies(),
      sameSite: "lax",
      path: "/api/auth/telegram-login",
      expires: new Date(started.expires_at),
    });
    return response;
  }
  if (body.action === "poll") {
    const token = (await cookies()).get(POLL_COOKIE)?.value;
    if (!token) return json({ detail: "Start again.", code: "expired" }, 410);
    const upstream = await apiRequest("/v1/auth/telegram/login/poll", {
      method: "POST",
      body: { poll_token: token },
    });
    if (upstream.status === 202) return json({ status: "pending" }, 202);
    if (!upstream.ok) {
      const error = await relayError(upstream);
      // Refused or expired. After any other failure the browser asks again, and an
      // approval already given in Telegram must still be collectable.
      if (upstream.status !== 403 && upstream.status !== 410) return error;
      error.cookies.set(POLL_COOKIE, "", {
        ...clearedCookieOptions(),
        path: "/api/auth/telegram-login",
      });
      return error;
    }
    const session = (await upstream.json()) as SessionToken;
    const response = json({ status: "approved", expires_at: session.expires_at });
    response.cookies.set(POLL_COOKIE, "", {
      ...clearedCookieOptions(),
      path: "/api/auth/telegram-login",
    });
    startSession(response.headers, session);
    return response;
  }
  return json({ detail: "Invalid request.", code: "bad_request" }, 400);
}
