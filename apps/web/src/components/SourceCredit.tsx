import type { JobSummary } from "@/lib/api/types";

/** The credit a provider's terms require wherever its jobs are shown. */
export function SourceCredit({ credit }: { credit: JobSummary["source_credit"] }) {
  if (!credit) return null;
  return (
    <>
      via{" "}
      {credit.url ? (
        <a href={credit.url} target="_blank" rel="noopener noreferrer">
          {credit.name}
        </a>
      ) : (
        credit.name
      )}
    </>
  );
}
