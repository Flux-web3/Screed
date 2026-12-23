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

/** For other short-lived first-party cookies. Use `clearSession` for the session. */
export function clearedCookieOptions(): CookieOptions {
  return { httpOnly: true, secure: secureCookies(), sameSite: "lax", path: "/", maxAge: 0 };
}

function serialize(value: string, options: CookieOptions): string {
  return [
    `${SESSION_COOKIE}=${encodeURIComponent(value)}`,
    `Path=${options.path}`,
    options.expires ? `Expires=${options.expires.toUTCString()}` : null,
    options.maxAge === undefined ? null : `Max-Age=${options.maxAge}`,
    options.secure ? "Secure" : null,
    "HttpOnly",
    `SameSite=${options.sameSite === "none" ? "None" : "Lax"}`,
    options.partitioned ? "Partitioned" : null,
  ]
    .filter(Boolean)
    .join("; ");
}

/**
 * The website cookie and the Mini App cookie have the same name but are two
 * cookies: browsers keep partitioned ones in a separate jar, and only a
 * `Set-Cookie` with the same attributes removes one. `response.cookies` holds
 * one entry per name, so these write the headers directly. Call them after any
 * `response.cookies.set`, which rewrites every `Set-Cookie` header.
 */
function expire(headers: Headers, variant: { miniApp: boolean }): void {
  headers.append(
    "Set-Cookie",
    serialize("", { ...sessionCookieOptions(new Date(0), variant), maxAge: 0 }),
  );
}

/** Sign this browser out, however it signed in. */
export function clearSession(headers: Headers): void {
  expire(headers, { miniApp: false });
  expire(headers, { miniApp: true });
}

/** Sign in, replacing a session left by the other way of signing in. */
export function startSession(
  headers: Headers,
  session: { access_token: string; expires_at: string },
  { miniApp = false }: { miniApp?: boolean } = {},
): void {
  // First: a browser without partitioned cookies has one jar, so this would
  // otherwise remove the cookie set below.
  expire(headers, { miniApp: !miniApp });
  headers.append(
    "Set-Cookie",
    serialize(session.access_token, sessionCookieOptions(session.expires_at, { miniApp })),
  );
}

/** Every session token the browser sent: it may hold one of each kind. */
export function sessionTokens(cookieHeader: string | null): string[] {
  const values = (cookieHeader ?? "")
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part.startsWith(`${SESSION_COOKIE}=`))
    .map((part) => {
      try {
        return decodeURIComponent(part.slice(SESSION_COOKIE.length + 1));
      } catch {
        return "";
      }
    });
  return [...new Set(values.filter(Boolean))].slice(0, 4);
}
