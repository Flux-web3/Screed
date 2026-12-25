/**
 * Jobs opened or marked as unviewed in this tab. "Back" shows a list as it was, from the
 * browser's memory: this puts the label right at once, before the server is asked again.
 */
let changed: ReadonlyMap<string, boolean> = new Map();
const listeners = new Set<() => void>();

function change(next: ReadonlyMap<string, boolean>) {
  changed = next;
  for (const listener of listeners) listener();
}

export const markViewed = (id: string, viewed: boolean) =>
  change(new Map([...changed, [id, viewed]]));
/** Of the jobs this tab knows, and `ids`, none is viewed any more. */
export const markAllUnviewed = (ids: string[]) =>
  change(new Map([...changed.keys(), ...ids].map((id) => [id, false])));
/** On signing in or out: the next person on this tab must not see what this one opened. */
export const forgetViewed = () => change(new Map());

/** What this tab knows about the job, or `undefined` when the server's answer holds. */
export const viewedHere = (id: string) => changed.get(id);
export function onViewedChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
