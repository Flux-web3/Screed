"use client";

import { ErrorState } from "@/components/States";

export default function JobsError({ reset }: { error: Error; reset: () => void }) {
  return <ErrorState message="Jobs could not be loaded right now." onRetry={reset} />;
}
