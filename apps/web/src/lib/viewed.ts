/**
 * Jobs opened in this tab. "Back" shows the list as it was, from the browser's memory: this
 * takes the opened job out of it at once, before the server is asked again.
 */
let opened: ReadonlySet<string> = new Set();
const NONE: ReadonlySet<string> = new Set();
const listeners = new Set<() => void>();

function change(next: ReadonlySet<string>) {
  opened = next;
  for (const listener of listeners) listener();
}

export const markOpened = (id: string) => change(new Set([...opened, id]));
export const markPutBack = (ids: string[]) =>
  change(new Set([...opened].filter((id) => !ids.includes(id))));

export const openedJobs = () => opened;
export const noOpenedJobs = () => NONE;
export function onOpenedChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
