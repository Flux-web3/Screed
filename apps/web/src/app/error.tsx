"use client";

import { ErrorState } from "@/components/States";

export default function RootError({ retry }: { error: Error; retry: () => void }) {
  return (
    <>
      <h1>Something went wrong</h1>
      <ErrorState message="This page could not be loaded. Please try again." onRetry={retry} />
    </>
  );
}
