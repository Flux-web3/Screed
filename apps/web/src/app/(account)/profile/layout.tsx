import type { ReactNode } from "react";

import { ProfileNav } from "@/components/ProfileNav";

export default function ProfileLayout({ children }: { children: ReactNode }) {
  return (
    <div>
      <h1>Your profile</h1>
      <p className="small muted">
        Private to you. SCREED has no public profiles and no recruiter access.
      </p>
      <ProfileNav />
      {children}
    </div>
  );
}
