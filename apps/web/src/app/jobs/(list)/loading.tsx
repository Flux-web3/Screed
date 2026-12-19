/* Only the search list streams a loading skeleton; job details render whole so a missing job returns HTTP 404. */
import { LoadingList } from "@/components/States";

export default function Loading() {
  return (
    <>
      <h1>Find jobs</h1>
      <LoadingList label="Loading jobs" />
    </>
  );
}
