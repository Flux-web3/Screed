import type { NextResponse } from "next/server";

import { forwardDocument } from "@/lib/upload";

/** Resume upload. */
export async function POST(request: Request): Promise<NextResponse> {
  const filename = (request.headers.get("x-filename") ?? "resume").slice(0, 200);
  return forwardDocument(request, "/v1/me/resumes", { "X-Filename": encodeURIComponent(filename) });
}
