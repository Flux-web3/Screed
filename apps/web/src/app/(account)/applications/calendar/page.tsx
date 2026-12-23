import { Suspense } from "react";

import { CalendarView } from "@/components/CalendarView";
import { PageHead } from "@/components/ui";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Calendar" };

export default async function CalendarPage() {
  await requireLinkedAccount("/applications/calendar");
  return (
    <>
      <PageHead
        title="Calendar"
        lede="Interviews, assessments, follow-ups, reminders and closing dates."
      />
      <Suspense>
        <CalendarView />
      </Suspense>
    </>
  );
}
