/** The browser session: an HttpOnly cookie holding the SCREED session token.
 *  Set and cleared only by the same-origin route handlers under /api/auth.
 *  Never readable by JavaScript and never placed in URLs or localStorage. */
import { secureCookies } from "./config";

export const SESSION_COOKIE = "screed_session";

export type CookieOptions = {
  httpOnly: true;
  secure: boolean;
  sameSite: "lax" | "none";
  path: "/";
  expires?: Date;
  maxAge?: number;
  partitioned?: boolean;
};

/**
 * Lax for the website. Inside Telegram's web client the Mini App runs in a
 * cross-site iframe, where a Lax cookie is not sent, so a Mini App sign-in uses
 * SameSite=None + Secure + Partitioned (CHIPS). CSRF is still blocked by the
 * Origin check and custom header on every mutation (see bff.ts).
 */
export function sessionCookieOptions(
  expiresAt: string | Date,
  { miniApp = false }: { miniApp?: boolean } = {},
): CookieOptions {
  const secure = secureCookies() || miniApp;
  return {
    httpOnly: true,
    secure,
    sameSite: miniApp ? "none" : "lax",
    path: "/",
    expires: new Date(expiresAt),
    ...(miniApp ? { partitioned: true } : {}),
  };
}

export function clearedCookieOptions(): CookieOptions {
  return { httpOnly: true, secure: secureCookies(), sameSite: "lax", path: "/", maxAge: 0 };
}
