// Pure helpers for the command palette (Ctrl+K). Unit-tested with vitest.

export interface Command {
  id: string;
  group: string;
  label: string;
  hint?: string;
  keywords?: string;
}

/** Lower-case, strip accents and Arabic diacritics so "reglages" finds "Réglages". */
export function normalize(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ًͯ-ٟ]/g, "")
    .toLowerCase()
    .trim();
}

/**
 * Score how well a command matches the query (0 = no match).
 * Prefix of the label > start of a word > anywhere in the label > keywords > letters in order.
 */
export function matchScore(cmd: Command, query: string): number {
  const q = normalize(query);
  if (!q) return 1;
  const label = normalize(cmd.label);
  const extra = normalize(`${cmd.keywords ?? ""} ${cmd.hint ?? ""}`);
  if (label.startsWith(q)) return 100 - Math.min(label.length - q.length, 40) / 100;
  if (label.split(/[\s/·'’-]+/).some((w) => w.startsWith(q))) return 80;
  if (label.includes(q)) return 60;
  if (extra.includes(q)) return 40;
  let i = 0;
  for (const ch of label) if (ch === q[i]) i++;
  return i === q.length ? 20 : 0;
}

export function rankCommands<T extends Command>(commands: T[], query: string, limit = 12): T[] {
  return commands
    .map((c, idx) => ({ c, s: matchScore(c, query), idx }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s || a.idx - b.idx)
    .slice(0, limit)
    .map((x) => x.c);
}

/** Keep the highlighted row inside the list when it shrinks or with arrow keys. */
export function moveSelection(current: number, delta: number, length: number): number {
  if (length <= 0) return 0;
  return (current + delta + length) % length;
}
