/**
 * Marks policy pages as drafts. The pages describe what the software does
 * today; every policy decision is marked as pending, and nothing on them has
 * been reviewed by a lawyer or approved by the owner.
 */
export function LegalDraftNotice() {
  return (
    <div role="note" className="notice notice--error">
      <p>
        <strong>Draft — not legally reviewed or approved.</strong> This page describes how the
        SCREED software currently handles data so it can be reviewed. It is not a final policy, and
        items marked “pending” have not been decided.
      </p>
    </div>
  );
}

export function Pending({ children }: { children: React.ReactNode }) {
  return (
    <p className="small muted">
      <strong>Pending owner/legal decision:</strong> {children}
    </p>
  );
}
