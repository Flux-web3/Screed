/**
 * Labels changed in this tab. "Back" shows a list as it was, from the browser's memory: this
 * puts the label right at once, before the server is asked again.
 */
function tabMemory() {
  let changed: ReadonlyMap<string, boolean> = new Map();
  const listeners = new Set<() => void>();
  const set = (next: ReadonlyMap<string, boolean>) => {
    changed = next;
    for (const listener of listeners) listener();
  };
  return {
    entries: () => changed,
    set,
    /** What this tab knows about the job, or `undefined` when the server's answer holds. */
    get: (id: string) => changed.get(id),
    listen: (listener: () => void): (() => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

const viewed = tabMemory();
export const viewedHere = viewed.get;
export const onViewedChange = viewed.listen;
export const markViewed = (id: string, on: boolean) =>
  viewed.set(new Map([...viewed.entries(), [id, on]]));
/** Of the jobs this tab knows, and `ids`, none is viewed any more. */
export const markAllUnviewed = (ids: string[]) =>
  viewed.set(new Map([...viewed.entries().keys(), ...ids].map((id) => [id, false])));
export const forgetViewed = () => viewed.set(new Map());

const notInterested = tabMemory();
export const notInterestedHere = notInterested.get;
export const onNotInterestedChange = notInterested.listen;
/**
 * This mark also covers copies of the job, which only the server knows. So what was
 * remembered the other way round may be out of date: a copy may have changed with it.
 */
export const markNotInterested = (id: string, on: boolean) =>
  notInterested.set(
    new Map([...[...notInterested.entries()].filter(([, was]) => was === on), [id, on]]),
  );
export const markNoneNotInterested = (ids: string[]) =>
  notInterested.set(new Map([...notInterested.entries().keys(), ...ids].map((id) => [id, false])));
export const forgetNotInterested = () => notInterested.set(new Map());

/** On signing in or out: the next person on this tab must not see this one's labels. */
export function forgetLabels() {
  forgetViewed();
  forgetNotInterested();
}
