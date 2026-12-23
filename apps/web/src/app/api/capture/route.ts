import type { NextResponse } from "next/server";

import { forwardDocument } from "@/lib/upload";

/** A vacancy as a PDF or Word file, read for review. */
export async function POST(request: Request): Promise<NextResponse> {
  const link = (request.headers.get("x-source-url") ?? "").slice(0, 2048);
  return forwardDocument(request, "/v1/me/captures/file", link ? { "X-Source-Url": link } : {});
}
