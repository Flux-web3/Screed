"use client";

import { ErrorState } from "@/components/States";

export default function RootError({ reset }: { error: Error; reset: () => void }) {
  return (
    <>
      <h1>Something went wrong</h1>
      <ErrorState message="This page could not be loaded. Please try again." onRetry={reset} />
    </>
  );
}
