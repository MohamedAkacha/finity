import { describe, expect, it } from "vitest";
import { centeredScrollTop, confidenceLevel, entryTotals, formatTND, isolateLtr, orderFields, parseAmount, scaleBox, statusLabel } from "./format";

describe("formatTND", () => {
  it("formats with 3 decimals and space thousands", () => {
    expect(formatTND(1191.5)).toBe("1 191,500");
    expect(formatTND("1000000")).toBe("1 000 000,000");
    expect(formatTND(-25)).toBe("-25,000");
    expect(formatTND(null)).toBe("");
  });
});

describe("parseAmount", () => {
  it("accepts French and dotted formats", () => {
    expect(parseAmount("1 191,500")).toBe(1191.5);
    expect(parseAmount("1.191,500")).toBe(1191.5);
    expect(parseAmount("1191.5")).toBe(1191.5);
    expect(parseAmount("abc")).toBeNull();
    expect(parseAmount("")).toBeNull();
  });
});

describe("entryTotals", () => {
  it("detects balanced and unbalanced entries without float drift", () => {
    const lines = [
      { account: "607", label: "", debit: "0.1", credit: "" },
      { account: "4366", label: "", debit: "0.2", credit: "" },
      { account: "401", label: "", debit: "", credit: "0.3" },
    ];
    expect(entryTotals(lines).balanced).toBe(true);
    lines[2].credit = "0.5";
    expect(entryTotals(lines).balanced).toBe(false);
  });
});

describe("misc", () => {
  it("labels statuses and confidence", () => {
    expect(statusLabel("to_review")).toBe("À réviser");
    expect(statusLabel("unknown")).toBe("unknown");
    expect(confidenceLevel(0.95)).toBe("high");
    expect(confidenceLevel(0.7)).toBe("medium");
    expect(confidenceLevel(0.2)).toBe("low");
  });

  it("scales boxes to the displayed image", () => {
    expect(scaleBox([100, 200, 300, 260], { width: 2000, height: 1000 }, { width: 1000, height: 500 })).toEqual({
      left: 50,
      top: 100,
      width: 100,
      height: 30,
    });
  });
});

describe("orderFields", () => {
  it("follows the schema order whatever order the database returns", () => {
    expect(orderFields(["date", "fodec", "number", "currency"], ["number", "date", "currency", "fodec"])).toEqual([
      "number",
      "date",
      "currency",
      "fodec",
    ]);
    expect(orderFields(["extra", "date", "number"], ["number", "date"])).toEqual(["number", "date", "extra"]);
  });
});

describe("isolateLtr", () => {
  it("keeps amounts left-to-right inside Arabic pages only", () => {
    expect(isolateLtr("2 380,000", true)).toBe("\u20662 380,000\u2069");
    expect(isolateLtr("2 380,000", false)).toBe("2 380,000");
    expect(isolateLtr("", true)).toBe("");
  });
});

describe("review viewer", () => {
  it("centres the highlighted value, also when it is at the top of the page", () => {
    // container 600px high at y=100, already scrolled to 900; value at y=50 on screen (above the view)
    expect(centeredScrollTop(900, 100, 600, 50, 20)).toBe(560);
    expect(centeredScrollTop(0, 100, 600, 120, 20)).toBe(0); // never negative
  });
});
