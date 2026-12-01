// Pure chart geometry (unit-tested). Rendering lives in components/Charts.tsx.

/** A "nice" axis maximum: 0 -> 4, 7 -> 8, 23 -> 25, 140 -> 150 */
export function niceMax(value: number): number {
  if (value <= 0) return 4;
  const exp = Math.pow(10, Math.floor(Math.log10(value)));
  const f = value / exp;
  const nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 4 ? 4 : f <= 5 ? 5 : 10;
  return nice * exp;
}

export interface Bar {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function barLayout(values: number[], width: number, height: number, gap = 6): { bars: Bar[]; max: number } {
  const max = niceMax(Math.max(0, ...values));
  const n = Math.max(1, values.length);
  const w = Math.max(1, (width - gap * (n - 1)) / n);
  return {
    max,
    bars: values.map((v, i) => {
      const h = (v / max) * height;
      return { x: i * (w + gap), y: height - h, width: w, height: h };
    }),
  };
}

export interface Arc {
  start: number; // radians
  end: number;
  fraction: number;
}

/** Donut segments; zero values are skipped, angles start at 12 o'clock */
export function donutArcs(values: number[]): Arc[] {
  const total = values.reduce((s, v) => s + Math.max(0, v), 0);
  if (total === 0) return values.map(() => ({ start: 0, end: 0, fraction: 0 }));
  let angle = -Math.PI / 2;
  return values.map((v) => {
    const fraction = Math.max(0, v) / total;
    const start = angle;
    angle += fraction * Math.PI * 2;
    return { start, end: angle, fraction };
  });
}

export function arcPath(cx: number, cy: number, r: number, inner: number, a: Arc): string {
  if (a.fraction <= 0) return "";
  // A full circle cannot be drawn with one arc command: stop just short of 360°
  const end = a.fraction >= 0.9999 ? a.start + Math.PI * 2 - 0.0001 : a.end;
  const large = end - a.start > Math.PI ? 1 : 0;
  const p = (radius: number, ang: number) => `${(cx + radius * Math.cos(ang)).toFixed(2)} ${(cy + radius * Math.sin(ang)).toFixed(2)}`;
  return [
    `M ${p(r, a.start)}`,
    `A ${r} ${r} 0 ${large} 1 ${p(r, end)}`,
    `L ${p(inner, end)}`,
    `A ${inner} ${inner} 0 ${large} 0 ${p(inner, a.start)}`,
    "Z",
  ].join(" ");
}

export function percent(part: number, total: number): number {
  return total > 0 ? Math.round((part / total) * 100) : 0;
}

export function greeting(hour: number): string {
  if (hour < 12) return "Bonjour";
  if (hour < 18) return "Bon après-midi";
  return "Bonsoir";
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}
