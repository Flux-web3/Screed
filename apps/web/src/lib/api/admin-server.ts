/**
 * Operator console API access (Server Components and route handlers only).
 * The admin token comes only from the /admin-scoped HttpOnly cookie and is sent
 * only to the SCREED API; it never reaches page JavaScript, URLs or logs.
 */
import "server-only";

import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { ADMIN_COOKIE, adminUiEnabled } from "../admin";
import { ApiError } from "./errors";
import { apiJson, apiRequest } from "./server";

/** The console is off unless explicitly enabled: then every /admin URL is a plain 404. */
export function requireAdminUi(): void {
  if (!adminUiEnabled()) notFound();
}

async function adminToken(): Promise<string | null> {
  return (await cookies()).get(ADMIN_COOKIE)?.value ?? null;
}

/** GET an admin endpoint; a missing or rejected token sends the operator to sign in. */
export async function adminGet<T>(path: string, query?: URLSearchParams): Promise<T> {
  requireAdminUi();
  const token = await adminToken();
  if (!token) redirect("/admin/login");
  const qs = query?.toString();
  try {
    return await apiJson<T>(`/v1/admin/${path}${qs ? `?${qs}` : ""}`, { token });
  } catch (caught) {
    if (caught instanceof ApiError && (caught.status === 401 || caught.status === 404)) {
      redirect("/admin/login?expired=1");
    }
    throw caught;
  }
}

/** POST to an admin endpoint (server actions only). Returns the API's status. */
export async function adminPost(path: string, body: unknown): Promise<number> {
  requireAdminUi();
  const token = await adminToken();
  if (!token) redirect("/admin/login");
  const response = await apiRequest(`/v1/admin/${path}`, { method: "POST", token, body });
  await response.text().catch(() => null);
  if (response.status === 401 || response.status === 404) redirect("/admin/login?expired=1");
  return response.status;
}

/** Whether the API accepts this token as its admin token. */
export async function adminTokenAccepted(
  token: string,
): Promise<"accepted" | "rejected" | "unavailable"> {
  const response = await apiRequest("/v1/admin/sources/readiness?limit=1", { token }).catch(
    () => null,
  );
  if (!response) return "unavailable";
  await response.text().catch(() => null);
  if (response.ok) return "accepted";
  if (response.status === 401 || response.status === 404) return "rejected";
  return "unavailable";
}
