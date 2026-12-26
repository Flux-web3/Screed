import { POSTED_WITHIN, postedLabel } from "@/lib/search";

/** "Date posted": by the date the job was first published, never by when it was refreshed. */
export function PostedWithin({
  chosen,
  all = "All eligible jobs",
  className = "field",
}: {
  chosen: string | null;
  /** The words for no choice. */
  all?: string;
  className?: string;
}) {
  return (
    <div className={className}>
      <label htmlFor="posted_within_days">Date posted</label>
      <select id="posted_within_days" name="posted_within_days" defaultValue={chosen ?? ""}>
        <option value="">{all}</option>
        {POSTED_WITHIN.map((days) => (
          <option key={days} value={days}>
            {postedLabel(days)}
          </option>
        ))}
      </select>
    </div>
  );
}
