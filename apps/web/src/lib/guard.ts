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
 * Telegram is SCREED's only alert channel. This holds whatever the server's bot
 * configuration: an unlinked account always goes to the Telegram screen, which
 * either runs onboarding or explains that Telegram is unavailable. Accounts that
 * are already linked are never affected.
 */
export async function requireLinkedAccount(path: string): Promise<AccountOut> {
  const account = await requireAccount(path);
  const status = await me.telegram();
  if (!status.linked) redirect(`/telegram?next=${encodeURIComponent(path)}`);
  return account;
}
