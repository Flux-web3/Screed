import { apiRequest } from "@/lib/api/server";
import { forbiddenUnlessSameOrigin, json } from "@/lib/route-helpers";
import { clearSession, sessionTokens } from "@/lib/session";

/** Revoke the API session and clear the cookies (cleared even if the API is down). */
export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  await Promise.all(
    sessionTokens(request.headers.get("cookie")).map((token) =>
      apiRequest("/v1/auth/logout", { method: "POST", token }).catch(() => null),
    ),
  );
  const response = json({ ok: true });
  clearSession(response.headers);
  return response;
}
