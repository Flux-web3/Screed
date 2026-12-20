import { apiRequest } from "@/lib/api/server";
import { forbiddenUnlessSameOrigin, json, readJson, relayError } from "@/lib/route-helpers";

/** Account creation (enumeration-safe 202 from the API). No session is created. */
export async function POST(request: Request) {
  const refused = forbiddenUnlessSameOrigin(request);
  if (refused) return refused;
  let body: { email?: unknown; password?: unknown; display_name?: unknown };
  try {
    body = (await readJson(request)) as typeof body;
  } catch {
    return json({ detail: "Invalid request.", code: "bad_request" }, 400);
  }
  const upstream = await apiRequest("/v1/auth/register", {
    method: "POST",
    body: {
      email: body.email,
      password: body.password,
      ...(typeof body.display_name === "string" && body.display_name.trim()
        ? { display_name: body.display_name }
        : {}),
    },
  });
  if (!upstream.ok) return relayError(upstream);
  return json(await upstream.json(), 202);
}
