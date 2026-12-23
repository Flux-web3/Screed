import { apiRequest } from "@/lib/api/server";
import type { SessionToken } from "@/lib/api/types";
import { forbiddenUnlessSameOrigin, json, readJson, relayError } from "@/lib/route-helpers";
import { startSession } from "@/lib/session";

/** Email + password → session cookie. The token never reaches page JavaScript. */
export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  let body: { email?: unknown; password?: unknown };
  try {
    body = (await readJson(request)) as typeof body;
  } catch {
    return json({ detail: "Invalid request.", code: "bad_request" }, 400);
  }
  if (typeof body.email !== "string" || typeof body.password !== "string") {
    return json({ detail: "Enter your email and password.", code: "bad_request" }, 400);
  }
  const upstream = await apiRequest("/v1/auth/login", {
    method: "POST",
    body: { email: body.email, password: body.password, client_label: "web" },
  });
  if (!upstream.ok) return relayError(upstream);
  const session = (await upstream.json()) as SessionToken;
  const response = json({ ok: true, expires_at: session.expires_at });
  startSession(response.headers, session);
  return response;
}
