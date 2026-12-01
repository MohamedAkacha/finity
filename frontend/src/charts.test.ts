import { describe, expect, it } from "vitest";
import { arcPath, barLayout, donutArcs, greeting, initials, niceMax, percent } from "./charts";

describe("niceMax", () => {
  it("rounds up to a readable axis value", () => {
    expect(niceMax(0)).toBe(4);
    expect(niceMax(7)).toBe(10);
    expect(niceMax(23)).toBe(25);
    expect(niceMax(140)).toBe(200);
    expect(niceMax(1)).toBe(1);
  });
});

describe("barLayout", () => {
  it("fills the width and scales heights to the max", () => {
    const { bars, max } = barLayout([0, 5, 10], 300, 100, 0);
    expect(max).toBe(10);
    expect(bars.map((b) => b.width)).toEqual([100, 100, 100]);
    expect(bars.map((b) => b.height)).toEqual([0, 50, 100]);
    expect(bars[2].y).toBe(0);
  });
});

describe("donutArcs", () => {
  it("splits the circle proportionally and skips empty data", () => {
    const arcs = donutArcs([1, 1, 2]);
    expect(arcs.map((a) => a.fraction)).toEqual([0.25, 0.25, 0.5]);
    expect(arcs[2].end).toBeCloseTo(-Math.PI / 2 + Math.PI * 2);
    expect(donutArcs([0, 0]).every((a) => a.fraction === 0)).toBe(true);
  });

  it("draws a full circle for a single value", () => {
    const [a] = donutArcs([5]);
    expect(arcPath(50, 50, 40, 30, a)).toContain("A 40 40 0 1 1");
    expect(arcPath(50, 50, 40, 30, { start: 0, end: 0, fraction: 0 })).toBe("");
  });
});

describe("text helpers", () => {
  it("formats percent, greeting and initials", () => {
    expect(percent(1, 3)).toBe(33);
    expect(percent(5, 0)).toBe(0);
    expect(greeting(9)).toBe("Bonjour");
    expect(greeting(15)).toBe("Bon après-midi");
    expect(greeting(20)).toBe("Bonsoir");
    expect(initials("Mohamed Akacha")).toBe("MA");
    expect(initials("ali")).toBe("A");
  });
});
