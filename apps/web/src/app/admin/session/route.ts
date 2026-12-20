import { ADMIN_COOKIE, adminCookieOptions, adminUiEnabled, plausibleAdminToken } from "@/lib/admin";
import { adminTokenAccepted } from "@/lib/api/admin-server";
import { forbiddenUnlessSameOrigin, json, readJson } from "@/lib/route-helpers";

const NOT_FOUND = { detail: "Not Found" };
const REJECTED = { detail: "That admin token was not accepted.", code: "admin_token_rejected" };

/** Operator sign-in: the API checks the token; only then is it kept in the /admin cookie. */
export async function POST(request: Request) {
  if (!adminUiEnabled()) return json(NOT_FOUND, 404);
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  let body: { token?: unknown };
  try {
    body = (await readJson(request, 2048)) as typeof body;
  } catch {
    return json({ detail: "Invalid request.", code: "bad_request" }, 400);
  }
  if (!plausibleAdminToken(body.token)) return json(REJECTED, 401);
  const verdict = await adminTokenAccepted(body.token);
  if (verdict === "unavailable") {
    return json({ detail: "The SCREED API is unavailable.", code: "api_unreachable" }, 503);
  }
  if (verdict === "rejected") return json(REJECTED, 401);
  const response = json({ ok: true });
  response.cookies.set(ADMIN_COOKIE, body.token, adminCookieOptions());
  return response;
}

/** Operator sign-out: clears the cookie. */
export async function DELETE(request: Request) {
  if (!adminUiEnabled()) return json(NOT_FOUND, 404);
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  const response = json({ ok: true });
  response.cookies.set(ADMIN_COOKIE, "", adminCookieOptions(0));
  return response;
}
