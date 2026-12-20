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
