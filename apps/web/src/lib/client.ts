"use client";
/**
 * Browser-side API calls, always through the same-origin BFF
 * (`/api/proxy/...`), which attaches the HttpOnly session cookie. Mutations
 * carry the CSRF header the BFF requires.
 */
import { ApiError, errorFromBody } from "./api/errors";
import { forgetLabels } from "./viewed";

type Init = { method?: string; body?: unknown; keepalive?: boolean };

export async function api<T>(path: string, init: Init = {}): Promise<T> {
  const method = init.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") headers["X-Screed-CSRF"] = "1";
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api/proxy/${path.replace(/^\/+/, "")}`, {
      method,
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      credentials: "same-origin",
      cache: "no-store",
      // Lets a request finish although its page is being left.
      keepalive: init.keepalive,
    });
  } catch {
    throw new ApiError(
      0,
      "network_error",
      "You appear to be offline. Check your connection and try again.",
    );
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) throw errorFromBody(response.status, body);
  return body as T;
}

/** POST to one of the /api/auth handlers (login, register, logout, telegram). */
export async function authAction<T>(action: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/auth/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
    cache: "no-store",
  }).catch(() => null);
  if (!response) {
    throw new ApiError(
      0,
      "network_error",
      "You appear to be offline. Check your connection and try again.",
    );
  }
  const text = await response.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = null;
  }
  if (!response.ok) throw errorFromBody(response.status, parsed);
  forgetLabels(); // Someone else may be on this tab now.
  return parsed as T;
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}
