"use client";

import { ErrorState } from "@/components/States";

export default function JobsError({ retry }: { error: Error; retry: () => void }) {
  return <ErrorState message="Jobs could not be loaded right now." onRetry={retry} />;
}
