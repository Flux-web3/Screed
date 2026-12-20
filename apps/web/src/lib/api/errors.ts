/** API error shape: `{detail, code}` from SCREED, or FastAPI's 422 list. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    /** Extra fields of the error body (e.g. `existing_application_id`). */
    public readonly extra: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type ValidationItem = { loc?: unknown[]; msg?: string };

export function errorFromBody(status: number, body: unknown): ApiError {
  if (body && typeof body === "object") {
    const record = body as { detail?: unknown; code?: unknown };
    const code = typeof record.code === "string" ? record.code : defaultCode(status);
    if (typeof record.detail === "string") {
      const { detail, code: _code, ...extra } = record as Record<string, unknown>;
      void _code;
      return new ApiError(status, code, detail as string, extra);
    }
    if (Array.isArray(record.detail)) {
      const messages = (record.detail as ValidationItem[])
        .map((item) => {
          const field = (item.loc ?? []).filter((p) => p !== "body" && p !== "query").join(".");
          return field ? `${field}: ${item.msg ?? "invalid"}` : (item.msg ?? "invalid");
        })
        .slice(0, 5);
      return new ApiError(status, "validation_error", messages.join("; ") || "Invalid input");
    }
  }
  return new ApiError(status, defaultCode(status), defaultMessage(status));
}

function defaultCode(status: number): string {
  if (status === 401) return "not_authenticated";
  if (status === 404) return "not_found";
  if (status === 429) return "rate_limited";
  return status >= 500 ? "server_error" : "request_failed";
}

export function defaultMessage(status: number): string {
  if (status === 401) return "Please sign in to continue.";
  if (status === 403) return "You do not have access to this.";
  if (status === 404) return "Not found.";
  if (status === 429) return "Too many attempts. Please wait a moment and try again.";
  if (status >= 500) return "SCREED is having trouble right now. Please try again.";
  return "The request could not be completed.";
}
