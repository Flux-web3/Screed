import "server-only";

import { redirect } from "next/navigation";

import { ApiError } from "./api/errors";
import { me, sessionToken } from "./api/server";
import type { AccountOut } from "./api/types";

/** Signed-in pages: redirect to sign-in when there is no valid session. */
export async function requireAccount(path: string): Promise<AccountOut> {
  const login = `/login?next=${encodeURIComponent(path)}`;
  if (!(await sessionToken())) redirect(login);
  try {
    return await me.account();
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) redirect(login);
    throw caught;
  }
}

/**
 * Product pages: a signed-in account must also have Telegram linked, because
 * Telegram is SCREED's only alert channel. Unlinked accounts are sent to the
 * Telegram onboarding screen, which returns them here once linked. When the
 * deployment has no bot configured at all, linking is impossible, so the page
 * stays reachable rather than locking every account out.
 */
export async function requireLinkedAccount(path: string): Promise<AccountOut> {
  const account = await requireAccount(path);
  const status = await me.telegram();
  if (status.configured && !status.linked) {
    redirect(`/telegram?next=${encodeURIComponent(path)}`);
  }
  return account;
}
