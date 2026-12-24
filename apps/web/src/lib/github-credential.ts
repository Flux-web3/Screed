/**
 * Short-lived GitHub access for the worker trigger, from Vercel Connect.
 *
 * No GitHub credential is stored in this project. The deployment proves its
 * identity with its own Vercel OIDC token, and Vercel Connect returns a GitHub App
 * installation token that GitHub expires after an hour. Every request asks for one
 * repository and one permission, whatever else the app was granted.
 *
 * This is the documented REST call (vercel.com/docs/connect/concepts/authentication,
 * "What's on the wire"). The SDK sends the same one, but adds 19 packages, has no
 * timeout, and puts response bodies into its error messages. Here only a status and
 * a short code ever leave this file besides the token itself.
 */
const TOKEN_API = "https://api.vercel.com/v1/connect/token";

/** GitHub has no narrower permission for starting a workflow (docs/WORKER_SCHEDULING.md). */
const TOKEN_REQUEST = {
  subject: { type: "app" },
  scopes: ["*"], // the connector's defaults, narrowed by authorizationDetails
  authorizationDetails: [
    {
      type: "github_app_installation",
      repositories: ["Flux-web3/Screed"],
      permissions: ["actions:write"],
    },
  ],
  // Longer than one trigger can take, so a token never expires halfway through.
  validityBufferMs: 5 * 60_000,
};

const TIMEOUT_MS = 8_000;
const RETRY_DELAY_MS = 10_000;

const CONNECTOR = /^github\/[A-Za-z0-9._-]{1,100}$/;
const JWT = /^[\w-]+\.[\w-]+\.[\w-]+$/;
/** Installation tokens only, never a user's. GitHub does not promise their length. */
const INSTALLATION_TOKEN = /^ghs_[A-Za-z0-9._-]{20,}$/;
/** Letters only, so that no token can pass as an error code and reach a log. */
const ERROR_CODE = /^[a-z_]{1,60}$/;

export type CredentialFailure = {
  /** `refused`: only the owner can fix it. `unavailable`: may pass by itself. */
  kind: "refused" | "unavailable";
  /** Vercel Connect's HTTP status, null when it did not answer or was not asked. */
  status: number | null;
  code: string;
};

export type Credential = { token: string } | { failure: CredentialFailure };

type Dependencies = {
  fetch: typeof fetch;
  now: () => Date;
  sleep: (ms: number) => Promise<void>;
};

export function isGitHubConnector(value: string): boolean {
  return CONNECTOR.test(value);
}

/** The deployment's own OIDC token: on the request in Vercel, else in the environment. */
export function vercelIdentity(headers: Headers, env: Record<string, string | undefined>) {
  return headers.get("x-vercel-oidc-token") ?? env.VERCEL_OIDC_TOKEN ?? "";
}

type Body = {
  token?: unknown;
  expiresAt?: unknown;
  connector?: { type?: unknown } | null;
  error?: { code?: unknown } | null;
} | null;

async function request(
  connector: string,
  identity: string,
  deps: Dependencies,
): Promise<Credential> {
  const failed = (
    kind: CredentialFailure["kind"],
    status: number | null,
    code: string,
  ): Credential => ({ failure: { kind, status, code } });

  let status: number;
  let body: Body;
  try {
    const response = await deps.fetch(`${TOKEN_API}/${encodeURIComponent(connector)}`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${identity}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(TOKEN_REQUEST),
      cache: "no-store",
      redirect: "error", // never carry the identity to another address
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    status = response.status;
    body = (await response.json().catch(() => null)) as Body;
  } catch {
    // Dropped on purpose: an error's text is never logged.
    return failed("unavailable", null, "no_answer");
  }

  if (status !== 200) {
    const code = String(body?.error?.code ?? "");
    const final = status < 500 && status !== 429;
    return failed(
      final ? "refused" : "unavailable",
      status,
      ERROR_CODE.test(code) ? code : "unknown",
    );
  }
  const { token, expiresAt } = body ?? {};
  if (
    body?.connector?.type !== "github" ||
    typeof token !== "string" ||
    !INSTALLATION_TOKEN.test(token)
  ) {
    return failed("refused", status, "unexpected_token");
  }
  if (typeof expiresAt !== "number" || !(expiresAt > deps.now().getTime())) {
    return failed("unavailable", status, "expired_token");
  }
  return { token };
}

/** A new token, asking a second time only after a failure that may pass by itself. */
export async function getGitHubToken(
  connector: string,
  identity: string,
  deps: Dependencies,
): Promise<Credential> {
  if (!JWT.test(identity)) {
    return { failure: { kind: "refused", status: null, code: "no_vercel_identity" } };
  }
  const first = await request(connector, identity, deps);
  if (!("failure" in first) || first.failure.kind === "refused") return first;
  await deps.sleep(RETRY_DELAY_MS);
  return request(connector, identity, deps);
}
