import type { ContactOut } from "@/lib/api/types";
import { CONTACT_ROLE_LABELS } from "@/lib/applications";

/** One person at the employer or agency, as form fields. */
export function ContactFields({ id, contact }: { id: string; contact?: ContactOut }) {
  return (
    <div className="grid-2">
      <div className="field">
        <label htmlFor={`${id}-name`}>Name</label>
        <input id={`${id}-name`} name="name" maxLength={200} defaultValue={contact?.name ?? ""} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-role`}>Role</label>
        <select id={`${id}-role`} name="role" defaultValue={contact?.role ?? "recruiter"}>
          {Object.entries(CONTACT_ROLE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-email`}>Email</label>
        <input
          id={`${id}-email`}
          name="email"
          type="email"
          maxLength={320}
          defaultValue={contact?.email ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-phone`}>Phone</label>
        <input
          id={`${id}-phone`}
          name="phone"
          type="tel"
          maxLength={50}
          defaultValue={contact?.phone ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-note`}>Note</label>
        <input id={`${id}-note`} name="note" maxLength={500} defaultValue={contact?.note ?? ""} />
      </div>
    </div>
  );
}
