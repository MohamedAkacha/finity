// Tiny app-wide signal: "credits or to-review counters may have changed, reload them".
export const REFRESH_EVENT = "finity:refresh-counters";

export function refreshCounters(delaysMs: number[] = [0]): void {
  for (const ms of delaysMs) setTimeout(() => window.dispatchEvent(new Event(REFRESH_EVENT)), ms);
}
