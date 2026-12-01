import { describe, expect, it } from "vitest";
import { matchScore, moveSelection, normalize, rankCommands } from "./palette";
import { initialTheme } from "./theme";

const cmds = [
  { id: "1", group: "Navigation", label: "Tableau de bord" },
  { id: "2", group: "Navigation", label: "Documents" },
  { id: "3", group: "Navigation", label: "Paramètres", keywords: "settings réglages" },
  { id: "4", group: "Clients", label: "Société Exemple", hint: "1234567A/M/000" },
  { id: "5", group: "Navigation", label: "المطابقة البنكية" },
];

describe("command palette search", () => {
  it("ignores accents, case and Arabic diacritics", () => {
    expect(normalize("  Paramètres ")).toBe("parametres");
    expect(normalize("المُطابَقة")).toBe("المطابقة");
  });

  it("ranks label prefix before word start before keywords", () => {
    expect(rankCommands(cmds, "doc")[0].id).toBe("2");
    expect(rankCommands(cmds, "bord")[0].id).toBe("1");
    expect(rankCommands(cmds, "reglages")[0].id).toBe("3");
    expect(rankCommands(cmds, "1234567")[0].id).toBe("4");
    expect(rankCommands(cmds, "البنكية")[0].id).toBe("5");
  });

  it("matches letters in order as a last resort and drops non-matches", () => {
    expect(matchScore(cmds[0], "tdb") > 0).toBe(true);
    expect(rankCommands(cmds, "zzz").length).toBe(0);
  });

  it("returns everything in original order for an empty query", () => {
    expect(rankCommands(cmds, "").map((c) => c.id)).toEqual(["1", "2", "3", "4", "5"]);
    expect(rankCommands(cmds, "", 2).length).toBe(2);
  });

  it("wraps the keyboard selection", () => {
    expect(moveSelection(0, -1, 5)).toBe(4);
    expect(moveSelection(4, 1, 5)).toBe(0);
    expect(moveSelection(3, 1, 0)).toBe(0);
  });
});

describe("theme", () => {
  it("prefers the saved choice, then the system setting", () => {
    expect(initialTheme("dark", false)).toBe("dark");
    expect(initialTheme("light", true)).toBe("light");
    expect(initialTheme(null, true)).toBe("dark");
    expect(initialTheme("weird", false)).toBe("light");
  });
});
